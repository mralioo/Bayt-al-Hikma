import io
from datetime import UTC, datetime

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from hikma import bootstrap
from hikma.adapters.http_api import create_api
from hikma.adapters.image_fetcher import ImageFetcher, is_public
from hikma.application.graph import page, tag
from hikma.application.indexing import PART, parts, plain
from hikma.domain.models import Analysis, HikmaError, Item, Source

NOW = datetime.now(UTC)
CONCEPTS = [("cat", "katze", "feline"), ("boat", "ship"), ("tax", "steuer"), ("red",)]


class FakeEmbedder:
    """Knows four ideas and several words for each."""

    name, error, loaded = "fake", "", True

    def ready(self, part):
        return self.loaded

    def warm(self, part):
        pass

    def _vector(self, text):
        v = np.array([float(any(w in text.lower() for w in c)) for c in CONCEPTS] + [0.01], np.float32)
        return v / np.linalg.norm(v)

    def texts(self, texts):
        return np.array([self._vector(t) for t in texts])

    def images(self, images):
        return np.array([self._vector("red" if i.getpixel((9, 9))[0] > 200 else "boat") for i in images])

    def image_query(self, text):
        return self._vector(text)


def picture(colour, size=(100, 100)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def city(tmp_path, monkeypatch):
    monkeypatch.setenv("MADINA_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("HIKMA_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HIKMA_NO_ENV_FILE", "1")
    asked = []

    def web(request):
        asked.append(str(request.url))
        return httpx.Response(200, content=picture("red" if "red" in request.url.path else "blue"))

    pictures = ImageFetcher(tmp_path / "vault", httpx.MockTransport(web), allowed=lambda host: True)
    app = bootstrap.build(analysts=[], embedder=FakeEmbedder(), pictures=pictures)
    app.asked = asked
    app.api = TestClient(create_api(app, tmp_path / "none"), base_url="http://localhost")

    def add(source, private=False, **texts):
        s = app.index.sources.add(Source("", source, "rss", f"https://{source}.example/feed", {}, private, True, 60))
        app.items.save([Item(external_id=t, title=t, text=x, url=f"https://{source}.example/{t}", source_id=s.id) for t, x in texts.items()])
        app.index.run_batch(NOW)
        return s

    app.add = add
    return app


def find(app, q):
    return app.api.get("/api/search", params={"q": q}).json()


def test_search_by_meaning_and_by_word_names_source_and_link(city):
    city.add("zoo", pets="A cat sleeps.", port="A boat leaves at 14:32.")
    hit = find(city, "Katze")["results"][0]
    assert (hit["title"], hit["source_name"], hit["url"], hit["found_by"]) == ("pets", "zoo", "https://zoo.example/pets", ["meaning"])
    assert hit["link"].startswith("/#item%3A") and "cat sleeps" in hit["snippet"]
    assert [r["title"] for r in find(city, "14:32")["results"]] == ["port"]
    assert find(city, '" OR * NEAR(')["images"] == []  # search syntax is only text


def test_words_still_work_while_the_model_loads(city):
    city.add("zoo", pets="A cat sleeps.")
    city.search.embedder.loaded = False
    answer = find(city, "sleep")
    assert answer["meaning"] is False and answer["results"][0]["title"] == "pets"


def test_index_follows_changes_and_removals(city):
    s = city.add("zoo", pets="A cat sleeps.")
    city.items.save([Item(external_id="pets", title="pets", text="About tax.", source_id=s.id)])
    city.index.run_batch(NOW)
    assert find(city, "feline")["results"] == [] and find(city, "steuer")["results"]
    city.sources.delete(s.id)
    city.index.run_batch(NOW)
    assert find(city, "tax")["results"] == [] and city.index.status()["documents"] == 0


def test_related_same_story_and_guess(city):
    city.add("a", one="cat boat", two="cat boat again", three="cat", far="tax")
    ids = {i["title"]: i["id"] for i in city.api.get("/api/library").json()}
    answer = city.api.get("/api/related", params={"id": ids["one"]}).json()
    assert [(r["title"], r["same_story"]) for r in answer["results"]] == [("two", True), ("three", False)]
    assert answer["guess"] is None
    city.add("b", x="cat 1", y="cat 2", z="cat 3", new="cat 4")
    for i in city.api.get("/api/library").json():
        if i["title"] in "xyz":
            city.library.judge(i["id"], "noise")
        if i["title"] == "new":
            new = i["id"]
    assert city.api.get("/api/related", params={"id": new}).json()["guess"] == {"verdict": "noise", "based_on": 3}


def test_pictures_are_found_and_shown_with_their_article(city):
    city.add("news", story="cat ![a red thing](https://img.example/red.png) ![](https://img.example/blue.png)")
    found = find(city, "red")["images"]
    assert [(i["alt"], i["url"], i["from"]["title"], i["from"]["url"]) for i in found] == [
        ("a red thing", "https://img.example/red.png", "story", "https://news.example/story")]
    assert city.api.get(found[0]["thumbnail"]).headers["content-type"] == "image/webp"
    assert len(city.api.get(found[0]["thumbnail"] + "/similar").json()) == 1
    assert city.api.get("/api/images/..%2Findex.db").status_code == 404


def test_pictures_of_private_items_are_not_loaded(city):
    city.add("mail", private=True, letter="cat ![x](https://track.example/red.png)")
    assert city.asked == [] and find(city, "cat")["results"]


def test_vault_pictures(city, tmp_path):
    folder = tmp_path / "vault" / "Attachments"
    folder.mkdir(parents=True)
    (folder / "my pic.png").write_bytes(picture("red"))
    (tmp_path / "secret.png").write_bytes(picture("red"))
    note = city.library.notes.create("Topics", "Boats", "![[my pic.png]] ![x](../../secret.png) boat", type="topic")
    city.index.run_batch(NOW)
    found = find(city, "red")["images"]
    assert len(found) == 1 and found[0]["from"]["id"] == "note:" + note["path"]


def test_feeds_cannot_reach_the_home_network(tmp_path):
    assert not any(is_public(h) for h in ("localhost", "127.0.0.1", "192.168.1.1", "10.0.0.1", "169.254.169.254", "::1", ""))

    def web(request):
        return httpx.Response(302, headers={"location": "http://192.168.1.1/x.png"})

    with pytest.raises(HikmaError, match="not allowed"):
        ImageFetcher(tmp_path, httpx.MockTransport(web), allowed=lambda h: h == "ok.example").get("https://ok.example/x.png")


def test_bad_pictures_are_skipped(tmp_path):
    def serve(content):
        return ImageFetcher(tmp_path, httpx.MockTransport(lambda r: httpx.Response(200, content=content)), allowed=lambda h: True)

    for content in (b"<svg/>", picture("red", (1, 1))):
        with pytest.raises(HikmaError):
            serve(content).get("https://x.example/a")


def test_graph_edges_name_their_proof(city):
    city.add("a", one="cat [repo](https://github.com/x/y/issues/1)", two="cat [code](https://github.com/x/y) [first](https://a.example/one)", far="tax")
    ids = {i["title"]: i["id"] for i in city.api.get("/api/library").json()}
    fact = {"subject": "Ada", "relation": "made", "object": "Engine"}
    people = [{"name": "Ada", "kind": "person"}, {"name": "Engine", "kind": "product"}]
    city.items.save_analyses([Analysis(ids["one"], 9, "Tools", ["math", "ada"], "s", "w", "m", people, [fact]), Analysis(ids["far"], 1, "Other", ["math"], "s", "w", "m")])
    city.library.notes.create("Topics", "Plan", "see [[Other]]", type="topic")
    city.library.notes.create("Topics", "Other", "x", type="topic")
    g = city.api.get("/api/graph").json()
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = {(nodes[e["from"]]["label"], e["label"], nodes[e["to"]]["label"]): e["evidence"] for e in g["edges"]}
    assert edges["Ada", "made", "Engine"] == [ids["one"]]
    assert edges["two", "links to", "one"] == [ids["two"]]
    assert ("one", "links to", "github.com/x/y") in edges and ("Plan", "links to", "Other") in edges
    assert any(k[1] == "similar" for k in edges)
    assert "topic:ada" not in nodes and nodes["name:ada"]["kind"] == "name"  # one node, not two
    assert "far" not in {n["label"] for n in g["nodes"]} and "topic:math" not in nodes  # noise, and a topic seen once
    assert all(nodes[i]["url"] for i in (ids["one"], ids["two"]))


def test_page_names():
    assert page("https://www.youtube.com/watch?v=ab-1&t=3") == "youtube.com/watch?v=ab-1"
    assert page("https://news.ycombinator.com/item?id=5") != page("https://news.ycombinator.com/item?id=6")
    assert tag("https://x.example/tags/local-llms/") == "local llms" and not tag("https://x.example/tagline")
    assert page("https://arxiv.org/pdf/2601.00001v2.pdf") == page("https://arxiv.org/abs/2601.00001")


def test_text_for_the_index():
    assert plain("<!-- ai:start -->[a](http://x) ![b](http://y) [[C|d]]") == "a b d"
    long = "word " * 1000 + "\n\nend"
    assert all(len(p) <= PART for p in parts(long)) and "".join(parts(long)).count("word") == 1000
