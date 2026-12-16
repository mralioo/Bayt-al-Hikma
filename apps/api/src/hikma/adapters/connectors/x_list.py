from datetime import datetime

import httpx
from pydantic import BaseModel, Field, SecretStr

from ...domain.models import HikmaError, Item


class XListConnector:
    """Official API: https://docs.x.com/x-api/lists/get-list-posts

    The endpoint cannot ask for "only newer posts", so every run pays for the
    posts it returns, also for ones already stored. Hence the daily interval.
    """

    kind = "x"
    label = "X List"
    help = "Official X API, about 0.005 USD per post read. Use a public List; a private one may not work with this token."
    private_by_default = False
    interval_minutes = 1440
    cost_per_item_usd = 0.005

    class Config(BaseModel):
        list_id: str = Field(title="List ID", pattern=r"^[0-9]{1,19}$", description="The number in the List's address")
        bearer_token: SecretStr = Field(title="Bearer token", min_length=1)
        posts_per_run: int = Field(50, title="Posts per run", ge=1, le=100)

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport

    def uri(self, config) -> str:
        return f"https://x.com/i/lists/{config.list_id}"

    def fetch(self, config, limit):
        count = min(config.posts_per_run, limit or 100)
        try:
            with httpx.Client(transport=self.transport, timeout=20) as http:
                answer = http.get(
                    f"https://api.x.com/2/lists/{config.list_id}/tweets",
                    params={
                        "max_results": count, "tweet.fields": "created_at,author_id",
                        "expansions": "author_id", "user.fields": "username",
                    },
                    headers={"Authorization": f"Bearer {config.bearer_token.get_secret_value()}"},
                ).raise_for_status().json()
        except httpx.HTTPStatusError as e:
            reasons = {401: "token refused", 403: "no access to this List", 404: "List not found", 429: "rate limit"}
            code = e.response.status_code
            raise HikmaError(f"X answered {code}: {reasons.get(code, 'request failed')}") from e
        except (httpx.HTTPError, ValueError) as e:
            raise HikmaError(f"could not read X: {type(e).__name__}") from e
        users = {u["id"]: u.get("username", "") for u in answer.get("includes", {}).get("users", [])}
        return [
            Item(
                external_id=post["id"], text=post.get("text", ""), author=users.get(post.get("author_id"), ""),
                url=f"https://x.com/i/status/{post['id']}",
                published=datetime.fromisoformat(post["created_at"]) if "created_at" in post else None,
            )
            for post in answer.get("data", [])
        ]
