"""Rate items: what is signal, what is noise, and why."""

import logging
from datetime import datetime, timedelta

from ..domain.models import Analysis, AnalystRefused, HikmaError
from ..domain.ports import AnalysisStore, Analyst, Profile, SourceRepository

log = logging.getLogger("hikma")
MAX_AGE_DAYS = 14  # older items are left unrated: rating an archive costs money and helps nobody
PAUSE = timedelta(minutes=10)
CORRECTIONS = 30


class AnalysisService:
    def __init__(self, sources: SourceRepository, items: AnalysisStore, profile: Profile, analysts: list[Analyst], budget_usd: float):
        self.sources, self.items, self.profile, self.analysts, self.budget = sources, items, profile, analysts, budget_usd
        self._resume: dict[str, datetime] = {}

    def allowed(self, analyst: Analyst) -> list[str]:
        """Sources this analyst may read. Private ones never reach a cloud model."""
        return [s.id for s in self.sources.all() if s.enabled and not (s.private and analyst.cloud)]

    def run_batch(self, now: datetime) -> int:
        """Let each available analyst rate one batch. The first one takes the public items."""
        return sum(self._run(a, now) for a in self.analysts if a.ready() and now >= self._resume.get(a.name, now))

    def _run(self, analyst: Analyst, now: datetime) -> int:
        if analyst.cloud and self.items.ai_spent_this_month() >= self.budget:
            return 0
        names = {s.id: s.name for s in self.sources.all()}
        allowed = self.allowed(analyst)
        found = self.items.pending(allowed, MAX_AGE_DAYS, analyst.batch) if allowed else []
        if not found:
            return 0
        batch = []
        for source_id, item in found:
            item.source_name = names.get(source_id, "")
            batch.append(item)
        unrated = [Analysis(i.id, None, why="The model could not rate this.", model=analyst.name) for i in batch]
        # A title can be private too. Removed sources count as private, since nobody can tell any more.
        open_to = {s.id for s in self.sources.all() if not s.private}
        learned = [c for c in self.profile.corrections() if not analyst.cloud or c.source_id in open_to][-CORRECTIONS:]
        try:
            ratings, cost = analyst.rate(batch, self.profile.interests(), learned)
        except AnalystRefused as e:
            # Saved as unrated, so that the same batch is not paid for again and again.
            self.items.save_analyses(unrated)
            self.items.log_run(analyst.name, len(batch), getattr(e, "cost_usd", 0.0), str(e))
            log.warning("%s: %s", analyst.name, e)
            return 0
        except HikmaError as e:
            self._resume[analyst.name] = now + PAUSE
            self.items.log_run(analyst.name, 0, 0.0, str(e))
            log.warning("%s: %s; next try in %s", analyst.name, e, PAUSE)
            return 0
        by_id = {r.item_id: r for r in ratings}
        self.items.save_analyses([by_id.get(u.item_id, u) for u in unrated])
        self.items.log_run(analyst.name, len(batch), cost, "")
        log.info("%s: %d rated, %.4f USD", analyst.name, len(by_id), cost)
        return len(by_id)

    def status(self) -> dict:
        ready = [a for a in self.analysts if a.ready()]
        cloud, local = any(a.cloud for a in ready), any(not a.cloud for a in ready)
        spent, last = self.items.ai_spent_this_month(), self.items.last_run()
        private = sum(s.private for s in self.sources.all())
        if not ready:
            message = ("No model yet. Choose one for the role default in the city's Models app (Sarraf), "
                       "or put ANTHROPIC_API_KEY in Bayt-al-Hikma/.env; rating then starts by itself.")
        elif last and last["error"]:
            message = f"Last rating failed: {last['error']}"
        elif cloud and spent >= self.budget:
            message = "The monthly budget for ratings is used up."
        elif private and not local:
            message = f"{private} private source(s) are not rated: that needs a model on this machine, in the role private of the city's Models app, or HIKMA_LOCAL_MODEL."
        else:
            message = ""
        return {"ready": bool(ready), "models": [a.name for a in ready], "spent_usd": spent, "budget_usd": self.budget, "message": message}
