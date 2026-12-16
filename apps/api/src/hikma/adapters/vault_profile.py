"""Your interests and corrections, in the vault: they are yours, not a cache."""

import json
import os
from pathlib import Path

from ..domain.models import VERDICTS, Correction

DEFAULT = """I build software and AI systems, and I am starting companies.

## Worth my time

- New ways to build with AI agents, with working code or measured results
- Engineering lessons from real systems
- Open-source tools I could use this month
- How founders found their first users

## Noise

- Announcements without substance, hype and predictions
- Funding news, sponsored posts and job ads
- News that will not matter in a month
"""


class VaultProfile:
    def __init__(self, vault: Path):
        self.text, self.log = vault / "_system" / "interests.md", vault / "_system" / "feedback.jsonl"

    def interests(self) -> str:
        return self.text.read_text(encoding="utf-8") if self.text.exists() else DEFAULT

    def set_interests(self, text: str) -> None:
        self.text.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.text.with_name(".interests.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.text)

    def _entries(self) -> list[dict]:
        if not self.log.exists():
            return []
        latest = {}
        for line in self.log.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
                if entry["verdict"] in VERDICTS:
                    latest.pop(entry["item"], None)  # the newest judgement counts, and counts as newest
                    latest[entry["item"]] = {"item": entry["item"], "title": str(entry["title"]), "verdict": entry["verdict"], "source": str(entry.get("source", ""))}
            except (ValueError, KeyError, TypeError):
                continue  # a line damaged by hand must not stop the rest
        return list(latest.values())

    def corrections(self) -> list[Correction]:
        return [Correction(e["title"], e["verdict"], e["source"]) for e in self._entries()]

    def verdicts(self) -> dict[str, str]:
        return {e["item"]: e["verdict"] for e in self._entries()}

    def correct(self, item_id: str, correction: Correction) -> None:
        c = correction
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"item": item_id, "source": c.source_id, "title": c.title, "verdict": c.verdict}, ensure_ascii=False) + "\n")
