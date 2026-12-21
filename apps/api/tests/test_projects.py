"""Projects: written in Obsidian on a node, kept in git, synced to the brain. Two made-up nodes, one made-up brain, real git."""

import json
import subprocess

import pytest
from fastapi.testclient import TestClient
from hikma.adapters.http_api import create_api
from hikma.adapters.projects import GitProjects, Obsidian, default_root
from hikma.bootstrap import build
from hikma.domain import project


def commits(folder) -> int:
    return int(subprocess.run(["git", "-c", "safe.directory=*", "rev-list", "--count", "--all"], cwd=folder, capture_output=True, text=True).stdout)


@pytest.fixture
def brain(tmp_path):
    (tmp_path / "brain" / "vaults" / "backlog").mkdir(parents=True)  # a vault the brain had before
    return tmp_path / "brain"


def node(tmp_path, brain, name):
    config = tmp_path / f"{name}-obsidian.json"
    config.write_text(json.dumps({"vaults": {"abc": {"path": "/elsewhere", "ts": 1}}, "frame": "native"}))
    return GitProjects(tmp_path / name / "Hikma", brain, name, Obsidian([config])), config


def test_git_status_is_counted_as_new_changed_and_removed():
    found = project.changes("?? Notes/a.md\nA  b.png\n M c.md\nR  d.md -> e.md\n D f.md\n")
    assert (found.new, found.changed, found.removed) == (2, 2, 1) and found.words() == "2 new, 2 changed, 1 removed"
    assert not project.changes("").any and project.message(project.changes(""), "lp1") == "nothing changed on lp1"
    for bad in ("", "../x", ".hidden", "a/b", "x.git", "a" * 61, "trailing."):
        with pytest.raises(ValueError):
            project.valid_name(bad)


def test_a_project_is_made_as_a_vault_with_git_and_obsidian_knows_it(tmp_path, brain):
    work, config = node(tmp_path, brain, "work")
    made = work.create("Thesis")
    folder = tmp_path / "work" / "Hikma" / "Thesis"
    assert (folder / ".obsidian").is_dir() and (folder / ".git").is_dir() and "workspace.json" in (folder / ".gitignore").read_text()
    vaults = json.loads(config.read_text())["vaults"]
    assert made["obsidian"] in vaults and vaults[made["obsidian"]]["path"] == str(folder) and "abc" in vaults
    assert json.loads(config.read_text())["frame"] == "native"  # the rest of Obsidian's settings stay
    assert work.open("Thesis")["obsidian"] == made["obsidian"]  # registered once, not again
    with pytest.raises(Exception, match="already here"):
        work.create("Thesis")
    with pytest.raises(Exception, match="vault of this name"):
        work.create("backlog")


def test_sync_copies_only_what_is_new_keeps_the_folders_and_follows_removals(tmp_path, brain):
    work, _ = node(tmp_path, brain, "work")
    work.create("Thesis")
    folder = tmp_path / "work" / "Hikma" / "Thesis"
    (folder / "Chapters" / "One").mkdir(parents=True)
    (folder / "Chapters" / "One" / "Intro.md").write_text("See ![[figure.png]].\n")
    (folder / "Chapters" / "One" / "figure.png").write_bytes(b"\x89PNG fake")
    (folder / ".obsidian" / "workspace.json").write_text("{}")  # this machine's window layout, never synced
    state = {p["name"]: p for p in work.all()["projects"]}["Thesis"]
    assert state["changes"]["new"] == 2 and not state["synced"]  # the note and its picture; the window layout is not counted

    first = work.sync("Thesis")
    copy = brain / "vaults" / "Thesis"
    assert first["sent"] and first["committed"] and first["synced"]
    assert (copy / "Chapters" / "One" / "figure.png").read_bytes() == b"\x89PNG fake"
    assert not (copy / ".obsidian" / "workspace.json").exists() and (brain / ".hikma" / "projects" / "Thesis.git").is_dir()
    hub_commits = commits(brain / ".hikma" / "projects" / "Thesis.git")

    again = work.sync("Thesis")  # nothing new: nothing written, no new commit
    assert not again["sent"] and again["copied"] == 0 and again["committed"] is None
    assert commits(brain / ".hikma" / "projects" / "Thesis.git") == hub_commits

    (folder / "Chapters" / "One" / "Intro.md").write_text("Changed.\n")
    (folder / "Chapters" / "One" / "figure.png").unlink()
    later = work.sync("Thesis")
    assert later["committed"] == "1 changed, 1 removed" and later["copied"] == 2
    assert (copy / "Chapters" / "One" / "Intro.md").read_text() == "Changed.\n" and not (copy / "Chapters" / "One" / "figure.png").exists()


def test_two_nodes_write_the_same_project_through_the_brain(tmp_path, brain):
    work, _ = node(tmp_path, brain, "work")
    lp1, _ = node(tmp_path, brain, "lp1")
    work.create("Thesis")
    a = tmp_path / "work" / "Hikma" / "Thesis"
    (a / "one.md").write_text("from work\n")
    work.sync("Thesis")
    assert [p for p in lp1.all()["projects"] if p["name"] == "Thesis"][0]["here"] is False  # on the brain, not here yet

    lp1.bring("Thesis")
    b = tmp_path / "lp1" / "Hikma" / "Thesis"
    assert (b / "one.md").read_text() == "from work\n" and lp1.all()["projects"][0]["synced"]
    (b / "two.md").write_text("from lp1\n")
    (a / "three.md").write_text("from work again\n")
    lp1.sync("Thesis")
    met = work.sync("Thesis")  # meets lp1's note, then sends its own
    assert met["received"] >= 1 and met["sent"]
    assert {p.name for p in (brain / "vaults" / "Thesis").glob("*.md")} == {"one.md", "two.md", "three.md"}

    (a / "one.md").write_text("work's words\n")
    work.sync("Thesis")
    lp1.sync("Thesis")  # brings work's change in by itself
    (a / "one.md").write_text("work again\n")
    (b / "one.md").write_text("lp1 at the same time\n")
    lp1.sync("Thesis")
    with pytest.raises(Exception, match="changed here and on another node"):
        work.sync("Thesis")
    assert (a / "one.md").read_text() == "work again\n"  # nothing lost, nothing half merged
    assert (brain / "vaults" / "Thesis" / "one.md").read_text() == "lp1 at the same time\n"


def test_without_the_brain_projects_are_made_but_not_synced(tmp_path):
    alone = GitProjects(tmp_path / "Hikma", tmp_path / "unplugged", "lp1", Obsidian([]))
    alone.create("Notes")
    assert alone.all()["brain"] is None and alone.create("Other")["obsidian"] is None
    with pytest.raises(Exception, match="not plugged in"):
        alone.sync("Notes")


def test_where_projects_live(tmp_path):
    assert default_root({"HIKMA_PROJECTS": str(tmp_path / "x")}) == tmp_path / "x"


def test_the_api_makes_lists_and_syncs_projects_and_refuses_other_sites(tmp_path, brain, monkeypatch):
    monkeypatch.setenv("MADINA_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("HIKMA_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HIKMA_NO_ENV_FILE", "1")
    work, _ = node(tmp_path, brain, "work")
    api = TestClient(create_api(build(analysts=[], projects=work)), base_url="http://localhost")
    assert api.post("/api/projects", json={"name": "Thesis"}).status_code == 201
    assert api.post("/api/projects", json={"name": "../up"}).status_code == 400
    (tmp_path / "work" / "Hikma" / "Thesis" / "a.md").write_text("x\n")
    listed = api.get("/api/projects").json()
    assert listed["brain"] == str(brain) and listed["projects"][0]["changes"]["new"] == 1
    assert api.post("/api/projects/Thesis/sync").json()["synced"] is True
    assert api.post("/api/projects/Nope/sync").status_code == 404
    assert api.post("/api/projects", json={"name": "X"}, headers={"Origin": "http://evil.example"}).status_code == 403
