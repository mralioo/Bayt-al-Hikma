"""Shelves: Dhakira's sources mounted in Bayt al-Hikma. Two made-up vaults, a fake Dhakira, no network."""

import httpx
import pytest
from fastapi.testclient import TestClient
from hikma.adapters.http_api import create_api
from hikma.adapters.shelves import DhakiraSources, windows_path
from hikma.bootstrap import build
from hikma.domain import shelf


def vaults(tmp_path):
    a, b = tmp_path / "brain" / "vaults" / "garden", tmp_path / "brain" / "vaults" / "kitchen"
    for folder, notes in ((a, {"Topics/Soil.md": "---\ntags: [plants, earth]\n---\nSee [[Compost]] and [[Rain]].\n",
                               "Topics/Compost.md": "Worms. #plants #recycling\n",
                               "Topics/Lonely.md": "Nothing here.\n",
                               ".obsidian/app.md": "settings, never a note\n"}),
                          (b, {"Compost.md": "Peels go here. #recycling\n[[Soil]]\n",
                               "Bread.md": "---\ntags: food\n---\nFlour and water.\n"})):
        for name, text in notes.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)
    return a, b


@pytest.fixture
def api(tmp_path, monkeypatch):
    a, b = vaults(tmp_path)
    known = [{"name": "garden", "path": str(a), "brain": "Test", "chunks": 12, "indexed": "2026-12-01T10:00:00", "there": True},
             {"name": "kitchen", "path": str(b), "brain": "Test", "chunks": 3, "there": True},
             {"name": "away", "path": str(tmp_path / "unplugged"), "there": False}]
    dhakira = DhakiraSources("http://dhakira", httpx.MockTransport(lambda r: httpx.Response(200, json={"sources": known})))
    monkeypatch.setenv("MADINA_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("HIKMA_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HIKMA_NO_ENV_FILE", "1")
    return TestClient(create_api(build(analysts=[], dhakira=dhakira)), base_url="http://localhost")


def test_tags_links_and_versions_are_read_as_obsidian_writes_them():
    p = shelf.page("s", "Topics/Soil.md", "---\ntags: [Plants, '#earth', bad tag!]\nversion: 3\nstatus: raw\n---\n"
                   "[[Compost|the heap]] [[Rain#Spring]] ![[picture.png]] #water\n```\n[[not a link]] #nope\n```\n")
    assert p.tags == ("plants", "earth", "water") and p.links == ("compost", "rain") and p.version == 3 and p.status == "raw"


def test_a_new_version_keeps_other_fields_and_counts_up():
    text, v = shelf.revise("---\ntags: [a]\nauthor: me\nversion: 2\n---\nold\n", "new\n", ["b", "#c"], "2026-12-21T10:00:00")
    parsed = shelf.split(text)
    assert v == 3 and parsed.front["author"] == "me" and parsed.front["tags"] == ["b", "c"] and parsed.body.strip() == "new"
    _, first = shelf.revise("plain note without frontmatter\n", "changed\n", None, "t")
    assert first == 2  # the plain note was version 1
    with pytest.raises(ValueError):
        shelf.revise("---\n: [broken\n---\nx\n", "y", None, "t")


def test_sources_are_listed_and_only_mounted_ones_can_be_opened(api):
    names = {s["name"]: s for s in api.get("/api/shelves").json()}
    assert set(names) == {"garden", "kitchen", "away"} and not any(s["mounted"] for s in names.values())
    assert names["away"]["there"] is False and names["garden"]["index"]["chunks"] == 12
    assert api.get("/api/shelves/garden/notes").status_code == 404
    assert api.put("/api/shelves/nope/mount", json={"on": True}).status_code == 404
    api.put("/api/shelves/garden/mount", json={"on": True})
    notes = {n["path"] for n in api.get("/api/shelves/garden/notes").json()}
    assert notes == {"Topics/Soil.md", "Topics/Compost.md", "Topics/Lonely.md"}  # .obsidian is never a note
    assert api.get("/api/shelves/garden/note", params={"path": "../kitchen/Bread.md"}).status_code == 404


def test_a_raw_note_is_written_into_the_chosen_source_then_versioned_with_its_history(api, tmp_path):
    api.put("/api/shelves/kitchen/mount", json={"on": True})
    r = api.post("/api/shelves/kitchen/notes", json={"title": "Soup: a/b", "body": "Leeks.", "tags": ["food", "#winter"]})
    assert r.status_code == 201, r.text
    note = r.json()
    assert note["path"] == "Inbox/Soup a b.md" and note["version"] == 1 and note["status"] == "raw" and note["tags"] == ["food", "winter"]
    saved = api.put("/api/shelves/kitchen/note", json={"path": note["path"], "body": "Leeks and potatoes.", "tags": ["food"], "stamp": note["stamp"]}).json()
    assert saved["version"] == 2 and saved["own_tags"] == ["food"] and saved["history"][0]["version"] == 1
    old = api.get("/api/shelves/kitchen/note/versions/1", params={"path": note["path"]}).json()
    assert old["body"].strip() == "Leeks."
    stale = api.put("/api/shelves/kitchen/note", json={"path": note["path"], "body": "x", "stamp": note["stamp"]})
    assert stale.status_code == 409
    assert (tmp_path / "brain" / "vaults" / "kitchen" / ".history" / "Inbox" / "Soup a b.md" / "v1.md").exists()
    assert "Soup a b" not in {n["title"] for n in api.get("/api/shelves/kitchen/notes").json() if n["path"].startswith(".history")}
    assert api.post("/api/shelves/kitchen/notes", json={"title": "x", "folder": ".history"}).status_code == 400


def test_the_graph_of_each_source_all_of_them_and_what_they_share(api):
    for s in ("garden", "kitchen"):
        api.put(f"/api/shelves/{s}/mount", json={"on": True})
    one = api.get("/api/shelves/graph", params={"sources": "garden"}).json()
    ids = {n["id"] for n in one["nodes"]}
    assert "garden:Topics/Soil.md" in ids and "missing:rain" in ids and "tag:plants" in ids and not any(i.startswith("kitchen:") for i in ids)
    both = api.get("/api/shelves/graph").json()
    kinds = {(e["from"], e["to"], e["kind"]) for e in both["edges"]}
    assert ("garden:Topics/Soil.md", "garden:Topics/Compost.md", "link") in kinds  # its own source first
    assert ("kitchen:Compost.md", "garden:Topics/Soil.md", "across") in kinds
    shared = api.get("/api/shelves/graph", params={"mode": "intersection"}).json()
    labels = {n["label"]: n["sources"] for n in shared["nodes"] if n["kind"] != "source"}
    assert labels == {"Compost": ["garden", "kitchen"], "#recycling": ["garden", "kitchen"]}  # only kitchen links to Soil


def test_statistics_per_source_with_the_state_of_its_index(api):
    for s in ("garden", "kitchen"):
        api.put(f"/api/shelves/{s}/mount", json={"on": True})
    st = api.get("/api/shelves/stats").json()
    g = st["sources"]["garden"]
    assert (g["notes"], g["links"], g["broken_links"], g["orphans"]) == (3, 2, 1, 1)
    assert g["top_tags"][0] == {"tag": "plants", "notes": 2} and g["index"]["chunks"] == 12
    assert st["shared"] == {"notes": 1, "tags": ["recycling"]}


def test_a_windows_drive_is_named_as_windows_names_it():
    assert windows_path("/mnt/d/Aql/vaults/x.md") == "D:\\Aql\\vaults\\x.md" and windows_path("/home/me/x.md") == "/home/me/x.md"


def test_each_file_has_a_kind_the_page_knows_how_to_show():
    kinds = {n: shelf.kind_of(n) for n in ("a/Plan.MD", "x.png", "Scan.pdf", "talk.mp3", "clip.webm", "cv.docx", "money.xlsx",
                                           "rows.csv", "deck.pptx", "page.html", "run.py", "Makefile", "blob.bin")}
    assert kinds == {"a/Plan.MD": "note", "x.png": "image", "Scan.pdf": "pdf", "talk.mp3": "audio", "clip.webm": "video",
                     "cv.docx": "word", "money.xlsx": "sheet", "rows.csv": "table", "deck.pptx": "slides", "page.html": "html",
                     "run.py": "text", "Makefile": "other", "blob.bin": "other"}


def test_files_are_listed_and_sent_as_they_are_but_nothing_runs_as_the_page(api, tmp_path):
    garden = tmp_path / "brain" / "vaults" / "garden"
    (garden / "Pictures").mkdir()
    (garden / "Pictures" / "bed.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (garden / "Plan.pdf").write_bytes(b"%PDF-1.4 fake")
    (garden / "Plan.md").write_text("The text Dhakira read from the PDF.\n")
    (garden / "trap.html").write_text("<script>fetch('/api/shelves/garden/mount', {method: 'PUT'})</script>")
    (garden / ".obsidian" / "workspace.json").write_text("{}")
    (tmp_path / "secret.txt").write_text("outside the vault")
    (garden / "link.txt").symlink_to(tmp_path / "secret.txt")
    api.put("/api/shelves/garden/mount", json={"on": True})

    files = {f["path"]: f for f in api.get("/api/shelves/garden/files").json()}
    assert set(files) == {"Pictures/bed.png", "Plan.pdf", "trap.html"}  # no notes, hidden folders or links
    assert files["Plan.pdf"]["kind"] == "pdf" and files["Plan.pdf"]["text_note"] == "Plan.md"
    assert files["Pictures/bed.png"]["text_note"] is None and files["Pictures/bed.png"]["size"] == 12

    picture = api.get("/api/shelves/garden/file", params={"path": "Pictures/bed.png"})
    assert picture.status_code == 200 and picture.content.startswith(b"\x89PNG") and picture.headers["content-type"] == "image/png"
    assert "sandbox" in picture.headers["content-security-policy"] and picture.headers["x-content-type-options"] == "nosniff"
    page = api.get("/api/shelves/garden/file", params={"path": "trap.html"})
    assert page.headers["content-security-policy"].startswith("sandbox;")  # its script gets an origin of its own
    pdf = api.get("/api/shelves/garden/file", params={"path": "Plan.pdf"})
    assert pdf.headers["content-type"] == "application/pdf" and "content-security-policy" not in pdf.headers
    assert pdf.headers["content-disposition"].startswith("inline")
    assert api.get("/api/shelves/garden/file", params={"path": "Plan.pdf", "download": True}).headers["content-disposition"].startswith("attachment")
    note = api.get("/api/shelves/garden/file", params={"path": "Topics/Soil.md"})
    assert note.headers["content-type"].startswith("text/plain")  # the raw text of a note
    for path in ("link.txt", "../../../secret.txt", ".obsidian/workspace.json", "/etc/passwd"):
        assert api.get("/api/shelves/garden/file", params={"path": path}).status_code == 404, path
    assert api.get("/api/shelves/kitchen/file", params={"path": "Bread.md"}).status_code == 404  # not mounted
    assert api.get("/api/shelves/garden/note", params={"path": "Plan.pdf"}).status_code == 404  # only notes are edited


def test_files_are_made_or_brought_into_a_folder_of_the_source_and_never_over_another(api, tmp_path):
    garden = tmp_path / "brain" / "vaults" / "garden"
    api.put("/api/shelves/garden/mount", json={"on": True})
    made = api.post("/api/shelves/garden/files", params={"file_name": "rows.csv", "folder": "Garden/Beds"}, content=b"a,b\n1,2\n")
    assert made.status_code == 201 and made.json()["path"] == "Garden/Beds/rows.csv" and made.json()["kind"] == "table"
    again = api.post("/api/shelves/garden/files", params={"file_name": "rows.csv", "folder": "Garden/Beds"}, content=b"other")
    assert again.json()["path"] == "Garden/Beds/rows 2.csv" and (garden / "Garden/Beds/rows.csv").read_bytes() == b"a,b\n1,2\n"
    assert "Garden/Beds/rows 2.csv" in {f["path"] for f in api.get("/api/shelves/garden/files").json()}
    note = api.post("/api/shelves/garden/notes", json={"title": "Deep", "body": "x", "tags": [], "folder": "Garden/Beds"})
    assert note.status_code == 201 and note.json()["path"] == "Garden/Beds/Deep.md"
    for name, folder in (("../x.txt", "Inbox"), ("x.txt", "../out"), ("x.txt", ".obsidian"), ("x.txt", "a/../../b"),
                         (".env", "Inbox"), ("Note.md", "Inbox"), ("no-ending", "Inbox"), ("x.txt", "/etc")):
        r = api.post("/api/shelves/garden/files", params={"file_name": name, "folder": folder}, content=b"x")
        assert r.status_code == 400, (name, folder)
    assert not (tmp_path / "brain" / "vaults" / "out").exists() and not (tmp_path / "brain" / "x.txt").exists()
    foreign = api.post("/api/shelves/garden/files", params={"file_name": "y.txt"}, content=b"x", headers={"Origin": "http://evil.example"})
    assert foreign.status_code == 403
    assert api.post("/api/shelves/kitchen/files", params={"file_name": "y.txt"}, content=b"x").status_code == 404  # not mounted
