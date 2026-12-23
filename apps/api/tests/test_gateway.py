"""#41: ratings go through the city's model gateway (Sarraf); private text only to its role `private`."""

import json
import re

import httpx
import pytest
from hikma.adapters.city_analyst import CityAnalyst, Preferred
from hikma.adapters.rating import CATEGORIES
from test_analysis import NOW, FakeAnalyst, by_title
from test_analysis import city as same_city

city = same_city  # the fixture of test_analysis, used by name


class Sarraf:
    """Sarraf as Bayt al-Hikma uses it: roles with a model, chat completions, and the price of each trace."""

    def __init__(self, roles=("default", "private"), json_schema=True):
        self.roles, self.json_schema, self.asked = roles, json_schema, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": r} for r in self.roles] + [{"id": "ollama/qwen3"}]})
        if request.url.path.startswith("/api/traces/"):
            return httpx.Response(200, json={"cost_usd": 0.25})
        body = json.loads(request.content)
        if "response_format" in body and not self.json_schema:
            return httpx.Response(400, json={"error": {"message": "response_format is not known"}})
        assert request.headers["x-madina-caller"] == "bayt-al-hikma"
        self.asked.append((body["model"], body["messages"][1]["content"]))
        titles = re.findall(r"^\s*(\d+)\.", body["messages"][1]["content"], re.M) or ["1"]
        ratings = [{"number": int(n), "score": 8, "category": CATEGORIES[0], "topics": ["x"], "summary": "S.", "why": "W.", "entities": [], "relations": []}
                   for n in titles]
        return httpx.Response(200, json={"id": "t1", "model": f"model-of-{body['model']}", "choices": [{"message": {"content": json.dumps({"ratings": ratings})}}]})


def down(request):
    raise httpx.ConnectError("Sarraf is off")


def pair(transport, cloud):
    return Preferred(CityAnalyst("default" if cloud else "private", httpx.MockTransport(transport)), FakeAnalyst(cloud=cloud))


def test_open_sources_ask_the_role_default_and_private_ones_only_the_role_private(city):
    sarraf = Sarraf()
    app, _ = city(pair(sarraf, True), pair(sarraf, False), private=True, files=("secret plan",))
    assert app.analysis.run_batch(NOW) == 1
    assert all(model == "private" for model, text in sarraf.asked if "secret plan" in text)
    assert any(model == "private" for model, _ in sarraf.asked)
    assert all("secret plan" not in text for model, text in sarraf.asked if model == "default")


def test_the_cost_from_sarraf_counts_for_the_monthly_budget(city):
    sarraf = Sarraf()
    app, api = city(pair(sarraf, True), files=("good tool",))
    assert app.analysis.run_batch(NOW) == 1 and by_title(api)["good tool"]["verdict"] == "signal"
    assert app.analysis.items.ai_spent_this_month() == pytest.approx(0.25)
    assert api.get("/api/analysis").json()["models"] == ["city:default"]


def test_a_model_that_does_not_know_the_answer_shape_is_asked_again_without_it(city):
    sarraf = Sarraf(json_schema=False)
    app, _ = city(pair(sarraf, True), files=("good tool",))
    assert app.analysis.run_batch(NOW) == 1 and [m for m, _ in sarraf.asked] == ["default"]


def test_without_sarraf_or_without_a_model_for_the_role_the_direct_model_answers_as_before(city):
    direct = FakeAnalyst(cloud=False)
    app, api = city(Preferred(CityAnalyst("private", httpx.MockTransport(down)), direct), private=True, files=("secret plan",))
    app.analysis.run_batch(NOW)
    assert direct.seen == ["secret plan"] and api.get("/api/analysis").json()["models"] == ["local"]
    empty, direct = Sarraf(roles=("default",)), FakeAnalyst(cloud=False)
    app, _ = city(Preferred(CityAnalyst("private", httpx.MockTransport(empty)), direct), private=True, files=("secret plan",))
    app.analysis.run_batch(NOW)
    assert direct.seen == ["secret plan"] and empty.asked == []


def test_a_pair_never_mixes_a_cloud_and_a_local_model():
    with pytest.raises(ValueError):
        Preferred(CityAnalyst("private"), FakeAnalyst(cloud=True))
