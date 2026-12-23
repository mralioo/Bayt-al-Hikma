"""Ratings through the city's model gateway (Sarraf), where keys, budget and traces are kept in one place.

Open sources ask the role `default`. Private ones ask the role `private`, which Sarraf fills only with models on the
owner's machines and refuses to fill otherwise; so private text never reaches a model in the cloud."""

import json
import os
import re

import httpx
from pydantic import ValidationError

from ..domain.models import AnalystRefused, HikmaError
from .rating import SYSTEM, Ratings, question, to_analyses


def gateway() -> str:
    return f"http://{os.environ.get('MADINA_SARRAF') or '127.0.0.1:8060'}"


class CityAnalyst:
    def __init__(self, role: str, transport: httpx.BaseTransport | None = None):
        self.role, self.transport = role, transport
        self.cloud = role != "private"  # the role `default` may hold a cloud model: the careful answer
        self.batch = 8 if self.cloud else 2  # small local models lose track of long lists
        self.name = f"city:{role}"

    def _http(self, timeout: float) -> httpx.Client:
        return httpx.Client(base_url=gateway(), transport=self.transport, timeout=timeout, trust_env=False, headers={"X-Madina-Caller": "bayt-al-hikma"})

    def ready(self) -> bool:
        """Sarraf answers and has a model for this role."""
        try:
            with self._http(3) as http:
                return self.role in {m["id"] for m in http.get("/v1/models").raise_for_status().json()["data"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False

    def rate(self, items, interests, corrections):
        schema = Ratings.model_json_schema()
        # Some models ignore `response_format`, so the shape is also part of the text.
        body = {"model": self.role, "messages": [
            {"role": "system", "content": f"{SYSTEM}\n\nAnswer only with one JSON object that follows this schema:\n{json.dumps(schema)}"},
            {"role": "user", "content": question(items, interests, corrections)}]}
        wish = {"response_format": {"type": "json_schema", "json_schema": {"name": "Ratings", "schema": schema}}}
        try:
            with self._http(600) as http:
                answer = http.post("/v1/chat/completions", json=body | wish)
                if answer.status_code in (400, 422):  # a model that does not know `response_format`
                    answer = http.post("/v1/chat/completions", json=body)
                if not answer.is_success:
                    raise HikmaError(f"the model gateway answered {answer.status_code}: {_message(answer)}")
                data = answer.json()
        except httpx.HTTPError as e:
            raise HikmaError("the model gateway (Sarraf) is not answering") from e
        cost = self._cost(data.get("id", ""))
        try:
            text = re.sub(r"^```\w*\n|\n?```$", "", data["choices"][0]["message"]["content"].strip())
            return to_analyses(Ratings.model_validate_json(text), items, data.get("model") or self.name), cost
        except (ValidationError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            refused = AnalystRefused("the answer could not be read")
            refused.cost_usd = cost
            raise refused from e

    def _cost(self, trace: str) -> float:
        """Sarraf knows the price; an answer is never lost because this fails."""
        try:
            with self._http(5) as http:
                return float(http.get(f"/api/traces/{trace}").raise_for_status().json()["cost_usd"] or 0)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return 0.0


def _message(answer: httpx.Response) -> str:
    try:
        return str(answer.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return answer.text[:200]


class Preferred:
    """The gateway when it answers, else the model set directly, as before Sarraf. Both read the same sources: a
    private pair is local on both sides, an open pair may be in the cloud on both."""

    def __init__(self, city: CityAnalyst, direct):
        if city.cloud != direct.cloud:
            raise ValueError("a pair must agree on whether text leaves the machine")
        self.city, self.direct, self.cloud = city, direct, city.cloud
        self._now = city

    def _pick(self):
        self._now = self.city if self.city.ready() else self.direct
        return self._now

    @property
    def name(self) -> str:
        return self._now.name

    @property
    def batch(self) -> int:
        return self._now.batch

    def ready(self) -> bool:
        return self._pick().ready()

    def rate(self, items, interests, corrections):
        return self._now.rate(items, interests, corrections)
