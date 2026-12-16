"""Ratings by a model on this machine, for private sources. HIKMA_LOCAL_MODEL names it."""

import os

import httpx
from pydantic import ValidationError

from ..domain.models import AnalystRefused, HikmaError
from .rating import SYSTEM, Ratings, question, to_analyses


class OllamaAnalyst:
    cloud = False
    batch = 2  # small models lose track of long lists

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    @property
    def name(self) -> str:
        return os.environ.get("HIKMA_LOCAL_MODEL", "")

    def ready(self) -> bool:
        # Ollama also offers models that run on its servers. Those are not private.
        return bool(self.name) and not self.name.endswith("cloud")

    def rate(self, items, interests, corrections):
        try:
            # Always this machine: the address is not a setting, so private text cannot be sent elsewhere.
            with httpx.Client(base_url="http://127.0.0.1:11434", transport=self.transport, timeout=600, trust_env=False) as http:
                answer = http.post("/api/chat", json={
                    "model": self.name, "stream": False, "format": Ratings.model_json_schema(), "options": {"num_ctx": 16384},
                    "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question(items, interests, corrections)}],
                }).raise_for_status().json()
        except httpx.HTTPStatusError as e:
            raise HikmaError(f"Ollama answered {e.response.status_code}. Is {self.name} installed? ollama pull {self.name}") from e
        except (httpx.HTTPError, ValueError) as e:
            raise HikmaError("Ollama is not answering") from e
        try:
            return to_analyses(Ratings.model_validate_json(answer["message"]["content"]), items, self.name), 0.0
        except (ValidationError, KeyError) as e:
            raise AnalystRefused("the local model's answer could not be read") from e
