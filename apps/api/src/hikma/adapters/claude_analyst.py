"""Ratings by Claude. Needs ANTHROPIC_API_KEY; HIKMA_MODEL chooses the model."""

import os

import anthropic

from ..domain.models import AnalystRefused, HikmaError
from .rating import SYSTEM, Ratings, question, to_analyses

# USD per million tokens, input and output. An unknown model counts as the most expensive one.
PRICES = {"claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.1, 0.5)}
DEAREST = (10, 50)
MAX_TOKENS = 16_000


def cost_usd(model: str, usage) -> float:
    price_in, price_out = PRICES.get(model, DEAREST)
    read = usage.input_tokens + (usage.cache_creation_input_tokens or 0) * 1.25 + (usage.cache_read_input_tokens or 0)
    return (read * price_in + usage.output_tokens * price_out) / 1_000_000


class ClaudeAnalyst:
    cloud = True
    batch = 8

    def __init__(self, client: anthropic.Anthropic | None = None):
        self._client = client

    @property
    def name(self) -> str:
        return os.environ.get("HIKMA_MODEL") or "claude-opus-5-5"

    def ready(self) -> bool:
        return bool(self._client or os.environ.get("ANTHROPIC_API_KEY"))

    def rate(self, items, interests, corrections):
        prompt = question(items, interests, corrections)
        client = self._client or anthropic.Anthropic()
        try:
            # On a safety refusal, for example of a security article, the API tries another model itself.
            extra = {} if "haiku" in self.name else {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
            answer = client.beta.messages.parse(
                model=self.name, max_tokens=MAX_TOKENS, system=SYSTEM, output_config={"effort": "low"}, output_format=Ratings,
                messages=[{"role": "user", "content": prompt}], **extra,
            )
        except anthropic.AuthenticationError as e:
            raise HikmaError("Claude refused the API key") from e
        except anthropic.PermissionDeniedError as e:
            raise HikmaError("this API key may not use the model") from e
        except anthropic.NotFoundError as e:
            raise HikmaError(f"there is no model named {self.name}") from e
        except anthropic.RateLimitError as e:
            raise HikmaError("rate limit reached") from e
        except anthropic.APIStatusError as e:
            raise HikmaError(f"Claude answered {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise HikmaError("could not reach Claude") from e
        except ValueError as e:  # the answer did not fit the shape, for example because it was cut off
            refused = AnalystRefused("the answer could not be read")
            # It was billed, but the bill is lost with the answer. Assume the most it can have cost.
            price_in, price_out = PRICES.get(self.name, DEAREST)
            refused.cost_usd = (len(prompt) / 3 * price_in + MAX_TOKENS * price_out) / 1_000_000
            raise refused from e
        cost = cost_usd(answer.model, answer.usage)
        if answer.stop_reason != "end_turn" or not answer.parsed_output:
            refused = AnalystRefused(f"no ratings (stop reason: {answer.stop_reason})")
            refused.cost_usd = cost
            raise refused
        return to_analyses(answer.parsed_output, items, answer.model), cost
