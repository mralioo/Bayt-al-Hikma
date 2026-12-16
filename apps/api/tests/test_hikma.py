import ast
import stat
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import httpx
import madina_qamus as qamus
import pytest
from fastapi.testclient import TestClient

import hikma
from hikma.adapters.connectors import CONNECTORS
from hikma.adapters.connectors import email as email_module
from hikma.adapters.connectors.folder import local_path
from hikma.adapters.connectors.rss import RssConnector
from hikma.adapters.connectors.x_list import XListConnector
from hikma.adapters.http_api import create_api
from hikma.application.pipeline import html_to_text
from hikma.bootstrap import build
from hikma.domain.models import HikmaError

FEED = """<?xml version="1.0"?><rss version="2.0"><channel><title>N</title>
<item><guid>1</guid><title>One &amp;amp; two</title><link>https://n.test/1</link>
<description>&lt;p&gt;Hello&lt;/p&gt;&lt;script&gt;bad()&lt;/script&gt;</description>
<pubDate>Tue, 15 Dec 2026 08:00:00 GMT</pubDate></item>
<item><guid>2</guid><title>Second</title><link>javascript:alert(1)</link></item></channel></rss>"""


def web(request):
    """Stands in for the internet: no test makes a real request."""
    if request.url.host == "down.test":
        return httpx.Response(503)
    if request.url.path == "/feed":
        return httpx.Response(200, text=FEED)
    if request.url.host == "plain.test":
        return httpx.Response(200, text="<html><body>no feed</body></html>")
    link = '<link rel="alternate" type="application/rss+xml" href="/feed">'
    return httpx.Response(200, text=f"<html><head>{link}</head></html>")


def x_api(request):
    assert request.headers["authorization"] == "Bearer tok"
    n = int(request.url.params["max_results"])
    posts = [
        {"id": str(i), "text": f"post {i}", "author_id": "9", "created_at": "2026-12-15T08:00:00.000Z"}
        for i in range(n)
    ]
    return httpx.Response(200, json={"data": posts, "includes": {"users": [{"id": "9", "username": "ada"}]}})


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("MADINA_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("HIKMA_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HIKMA_PAID_SOURCES_USD", "0.1")  # 20 posts
    fakes = {"rss": RssConnector(httpx.MockTransport(web)), "x": XListConnector(httpx.MockTransport(x_api))}
    monkeypatch.setenv("HIKMA_NO_ENV_FILE", "1")  # tests never use the real key
    return build(CONNECTORS | fakes, analysts=[])


@pytest.fixture
def api(app):
    return TestClient(create_api(app), base_url="http://localhost")


def due(app, **later):
    return app.ingest.run_due(datetime.now(UTC) + timedelta(**later))


def add(api, kind, config, **extra):
    r = api.post("/api/sources", json={"name": kind, "kind": kind, "config": config} | extra)
    assert r.status_code == 201, r.text
    return r.json()


def test_layers_point_inwards():
    root = Path(hikma.__file__).parent
    rules = {"domain": ("application", "adapters", "bootstrap"), "application": ("adapters", "bootstrap")}
    for layer, forbidden in rules.items():
        for path in (root / layer).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith(forbidden), f"{path} imports {node.module}"


def test_website_to_items_and_no_duplicates(app, api):
    s = add(api, "rss", {"url": "https://news.test"}, private=False)
    assert due(app) == 2
    assert due(app) == 0  # not due yet
    api.post(f"/api/sources/{s['id']}/sync")
    assert due(app) == 0  # fetched again, nothing new
    items = {i["external_id"]: i for i in api.get("/api/items").json()}
    assert len(items) == 2
    assert (items["1"]["title"], items["1"]["text"]) == ("One & two", "Hello")
    assert items["2"]["url"] == ""
    for i in items.values():
        qamus.validate(i)


def test_one_broken_source_does_not_stop_the_rest(app, api):
    bad = add(api, "rss", {"url": "https://down.test"})
    add(api, "rss", {"url": "https://news.test"})
    assert due(app) == 2
    state = {s["id"]: s["state"] for s in api.get("/api/sources").json()}
    assert "503" in state[bad["id"]]["last_error"]


def test_folder_reads_changes_and_skips(app, api, tmp_path):
    notes = tmp_path / "notes"
    for name in ("a.md", ".obsidian/x.md", "99_Templates/t.md", "sub/b.md", "pic.png"):
        (notes / name).parent.mkdir(parents=True, exist_ok=True)
        (notes / name).write_text(f"text of {name}")
    s = add(api, "folder", {"path": str(notes), "exclude": "99_Templates"})
    assert due(app) == 2
    (notes / "a.md").write_text("changed")
    api.post(f"/api/sources/{s['id']}/sync")
    assert due(app) == 0
    assert "changed" in [i["text"] for i in api.get("/api/items", params={"source": s["id"]}).json()]


def test_windows_path():
    assert local_path(r'"C:\Users\me\My Notes"') == Path("/mnt/c/Users/me/My Notes")


def test_paid_source_stops_at_the_budget(app, api):
    s = add(api, "x", {"list_id": "1", "bearer_token": "tok", "posts_per_run": 15})
    assert due(app) == 15
    due(app, days=1)  # only 5 posts are still affordable
    assert app.items.spent_this_month() == pytest.approx(0.1)
    due(app, days=2)
    assert "budget" in api.get("/api/sources").json()[0]["state"]["last_error"]
    assert app.items.spent_this_month() == pytest.approx(0.1)
    assert s["config"] == {"list_id": "1", "posts_per_run": 15}


def test_secrets_stay_out_of_vault_and_answers(app, api, tmp_path):
    s = add(api, "x", {"list_id": "1", "bearer_token": "tok"})
    assert "tok" not in api.get("/api/sources").text
    note = next((tmp_path / "vault/_system/sources").glob("*.md"))
    assert "tok" not in note.read_text()
    secrets = tmp_path / "data" / "secrets.json"
    assert '"tok"' in secrets.read_text()
    assert stat.S_IMODE(secrets.stat().st_mode) == 0o600
    # An empty secret on edit keeps the old one.
    r = api.patch(f"/api/sources/{s['id']}", json={"config": {"list_id": "2", "bearer_token": "", "posts_per_run": 3}})
    assert r.json()["uri"].endswith("/2")
    assert due(app) == 3
    assert api.delete(f"/api/sources/{s['id']}").status_code == 204
    assert "tok" not in secrets.read_text()
    assert api.get("/api/items").json() == [] and not note.exists()


def test_bad_settings_name_the_field_but_not_the_value(api):
    r = api.post("/api/preview", json={"kind": "x", "config": {"list_id": "my-secret", "bearer_token": "t"}})
    assert r.status_code == 400 and "list_id" in r.text and "my-secret" not in r.text
    assert api.post("/api/preview", json={"kind": "nope", "config": {}}).status_code == 400
    r = api.post("/api/preview", json={"kind": "rss", "config": {"url": "https://plain.test"}})
    assert "no feed" in r.json()["detail"]
    assert api.patch("/api/sources/source:none", json={"enabled": False}).status_code == 404


def test_pause_stops_the_schedule(app, api):
    s = add(api, "rss", {"url": "https://news.test"})
    assert due(app) == 2
    api.patch(f"/api/sources/{s['id']}", json={"enabled": False})
    app.items._set(s["id"], last_run="2026-01-01T00:00:00+00:00")
    due(app, days=3)
    last_run = app.items.state(s["id"]).last_run
    assert last_run == datetime(2026, 1, 1, tzinfo=UTC)  # unchanged, so it did not run


def test_other_websites_are_refused(api):
    assert api.post("/api/sources", json={}, headers={"Origin": "https://evil.test"}).status_code == 403
    assert api.get("/api/sources", headers={"Host": "evil.test"}).status_code == 400
    assert api.post("/api/sources", json={}, headers={"Origin": "http://localhost"}).status_code == 422


def test_html_to_text():
    assert html_to_text("<style>x{}</style><p>a<b>b</b></p><br><br><br><p>c &amp; d</p>") == "ab\n\nc & d"


class FakeImap:
    def __init__(self, *a, **k): ...
    def __enter__(self): return self
    def __exit__(self, *a): ...

    def login(self, user, password):
        if password != "good":
            raise email_module.imaplib.IMAP4.error("no")

    def select(self, folder, readonly):
        assert readonly
        return "OK", [b"2"]

    def search(self, charset, query):
        assert query.startswith("SINCE ")
        return "OK", [b"1 2"]

    def fetch(self, number, what):
        assert "PEEK" in what  # must not mark mails as read
        m = EmailMessage()
        m["From"] = "News <hi@mail.news.test>" if number == b"1" else "Bank <x@bank.test>"
        m["Subject"] = "Grüße"
        m["Message-ID"] = f"<{number.decode()}@t>"
        m["Date"] = "Tue, 15 Dec 2026 08:00:00 +0000"
        m.set_content("plain")
        m.add_alternative("<p>Rich</p>", subtype="html")
        return "OK", [(b"x", m.as_bytes()), b")"]


def test_email_reads_only_wanted_senders(monkeypatch):
    monkeypatch.setattr(email_module.imaplib, "IMAP4_SSL", FakeImap)
    c = CONNECTORS["email"]
    config = {"host": "h", "username": "u", "password": "good"}
    [item] = c.fetch(c.Config(**config, senders="news.test"), None)
    assert (item.title, item.text, item.author, item.external_id) == ("Grüße", "Rich", "News", "<1@t>")
    assert len(c.fetch(c.Config(**config), None)) == 2
    with pytest.raises(HikmaError, match="refused"):
        c.fetch(c.Config(**config | {"password": "bad"}), None)
