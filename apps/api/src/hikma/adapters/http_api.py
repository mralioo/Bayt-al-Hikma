"""HTTP API and the page that uses it. For this machine only: there is no login."""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from madina_usul.web import protect

from ..domain.models import VERDICTS, Conflict, HikmaError, NotFound

if TYPE_CHECKING:
    from ..bootstrap import App

SOURCES_PAGE = Path(__file__).parent.parent / "static" / "sources.html"
READER = Path(__file__).resolve().parents[4] / "web" / "dist"
Name = Annotated[str, Field(min_length=1, max_length=100)]
Interval = Annotated[int, Field(ge=1, le=60 * 24 * 30)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Preview(Body):
    kind: str
    config: dict
    source_id: str | None = None


class NewSource(Body):
    name: Name
    kind: str
    config: dict
    private: bool = True
    interval_minutes: Interval = 60


class SourceChanges(Body):
    name: Name = None
    config: dict = None
    private: bool = None
    enabled: bool = None
    interval_minutes: Interval = None


class Judgement(Body):
    verdict: Literal[VERDICTS]


class Interests(Body):
    text: Annotated[str, Field(max_length=20_000)]


class NewNote(Body):
    title: Annotated[str, Field(min_length=1, max_length=200)]


Tags = Annotated[list[Annotated[str, Field(max_length=60)]], Field(max_length=50)]


class Mount(Body):
    on: bool


class ProjectName(Body):
    name: Annotated[str, Field(min_length=1, max_length=60)]


class ShelfNote(Body):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    body: Annotated[str, Field(max_length=2_000_000)] = ""
    tags: Tags = []
    folder: Annotated[str, Field(min_length=1, max_length=60)] = "Inbox"


class ShelfText(Body):
    path: Annotated[str, Field(min_length=1, max_length=500)]
    body: Annotated[str, Field(max_length=2_000_000)]
    tags: Tags | None = None
    stamp: str


class NoteText(Body):
    path: str
    body: str
    version: str


def create_api(app: "App", reader: Path = READER) -> FastAPI:
    sources, items, library = app.sources, app.items, app.library
    api = FastAPI(title="Bayt al-Hikma")

    protect(api)

    @api.exception_handler(HikmaError)
    async def show_error(_, error: HikmaError):
        return JSONResponse({"detail": str(error)}, 404 if isinstance(error, NotFound) else 409 if isinstance(error, Conflict) else 400)

    @api.get("/sources", include_in_schema=False)
    def sources_page():
        return FileResponse(SOURCES_PAGE)

    @api.get("/api/connectors")
    def connectors():
        return sources.connectors()

    @api.get("/api/sources")
    def list_sources():
        return sources.overview()

    @api.post("/api/preview")
    def preview(body: Preview):
        found = sources.preview(body.kind, body.config, body.source_id)
        return [{"title": i.title, "author": i.author, "published": i.published} for i in found]

    @api.post("/api/sources", status_code=201)
    def create(body: NewSource):
        return sources.create(**body.model_dump())

    @api.patch("/api/sources/{source_id}")
    def update(source_id: str, body: SourceChanges):
        return sources.update(source_id, body.model_dump(exclude_unset=True))

    @api.delete("/api/sources/{source_id}", status_code=204)
    def delete(source_id: str):
        sources.delete(source_id)

    @api.post("/api/sources/{source_id}/sync", status_code=202)
    def sync(source_id: str):
        sources.request_sync(source_id)

    @api.get("/api/items")
    def list_items(source: str | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50):
        return items.latest(source, limit)

    @api.get("/api/spending")
    def spending():
        return {"spent_usd": items.spent_this_month(), "budget_usd": sources.fetcher.budget}

    @api.get("/api/library")
    def overview(limit: Annotated[int, Query(ge=1, le=2000)] = 500):
        return library.overview(limit)

    @api.get("/api/library/{item_id}")
    def item(item_id: str):
        return library.item(item_id)

    @api.put("/api/library/{item_id}/verdict")
    def judge(item_id: str, body: Judgement):
        return library.judge(item_id, body.verdict)

    @api.post("/api/library/{item_id}/keep", status_code=201)
    def keep(item_id: str):
        return library.keep(item_id)

    @api.get("/api/analysis")
    def analysis():
        return app.status()

    @api.get("/api/interests")
    def interests():
        return {"text": library.profile.interests()}

    @api.put("/api/interests", status_code=204)
    def set_interests(body: Interests):
        library.profile.set_interests(body.text)

    @api.get("/api/notes")
    def notes():
        return library.notes.overview()

    @api.post("/api/notes", status_code=201)
    def add_note(body: NewNote):
        return library.notes.create("Inbox", body.title, f"\n# {body.title}\n\n", type="topic", ai_generated=False)

    @api.get("/api/note")
    def note(path: str):
        return library.notes.read(path)

    @api.put("/api/note")
    def write_note(body: NoteText):
        return library.notes.write(body.path, body.body, body.version)

    @api.get("/api/search")
    def search(q: Annotated[str, Query(min_length=1, max_length=500)]):
        return app.search.search(q)

    @api.get("/api/related")
    def related(id: str):
        return app.search.related(id)

    @api.get("/api/images/{image_id}")
    def picture(image_id: str):
        if not app.search.index.image(image_id):
            raise NotFound("picture not found")
        return FileResponse(app.search.index.picture(image_id), media_type="image/webp")

    @api.get("/api/images/{image_id}/similar")
    def similar_images(image_id: str):
        return app.search.similar_images(image_id)

    @api.get("/api/graph")
    def graph(noise: bool = False, limit: Annotated[int, Query(ge=1, le=1000)] = 400):
        return app.graph.graph(limit, noise)

    # --- shelves: Dhakira's sources, mounted here ------------------------------------------------------------------

    def chosen(sources: str) -> list[str] | None:
        return [s for s in sources.split(",") if s] or None

    @api.get("/api/shelves")
    def shelves():
        return app.shelves.all()

    @api.put("/api/shelves/{name}/mount")
    def mount(name: str, body: Mount):
        return app.shelves.mount(name, body.on)

    @api.get("/api/shelves/graph")
    def shelf_graph(sources: str = "", mode: str = "union", tags: bool = True):
        return app.shelves.graph(chosen(sources), mode, tags)

    @api.get("/api/shelves/stats")
    def shelf_stats(sources: str = ""):
        return app.shelves.stats(chosen(sources))

    @api.get("/api/shelves/{name}/notes")
    def shelf_notes(name: str):
        return app.shelves.notes(name)

    @api.post("/api/shelves/{name}/notes", status_code=201)
    def shelf_new(name: str, body: ShelfNote):
        return app.shelves.create(name, body.title, body.body, body.tags, body.folder)

    @api.get("/api/shelves/{name}/note")
    def shelf_note(name: str, path: str):
        return app.shelves.read(name, path)

    @api.put("/api/shelves/{name}/note")
    def shelf_save(name: str, body: ShelfText):
        return app.shelves.save(name, body.path, body.body, body.tags, body.stamp)

    @api.get("/api/shelves/{name}/files")
    def shelf_files(name: str):
        return app.shelves.files(name)

    @api.get("/api/shelves/{name}/file")
    def shelf_file(name: str, path: str, download: bool = False):
        """A file of the source as it is. What could run scripts runs in a sandbox of its own origin, never as this page."""
        file, kind = app.shelves.open(name, path)
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=60"}
        if kind != "pdf":  # the browser's own PDF viewer refuses to open inside a sandbox; a PDF is shown by it, not run
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src data:; media-src 'self'; style-src 'unsafe-inline'"
        media = {"text": "text/plain; charset=utf-8", "table": "text/plain; charset=utf-8", "note": "text/plain; charset=utf-8",
                 "html": "text/html; charset=utf-8", "other": "application/octet-stream"}.get(kind)
        return FileResponse(file, media_type=media, headers=headers, filename=file.name,
                            content_disposition_type="attachment" if download or kind == "other" else "inline")

    @api.get("/api/shelves/{name}/note/versions/{version}")
    def shelf_old(name: str, version: Annotated[int, Field(ge=1)], path: str):
        return app.shelves.old(name, path, version)

    # --- projects: written in Obsidian on this node, synced to the brain ----------------------------------------------

    @api.get("/api/projects")
    def projects():
        return app.projects.all()

    @api.post("/api/projects", status_code=201)
    def project_new(body: ProjectName):
        return app.projects.create(body.name)

    @api.post("/api/projects/{name}/bring", status_code=201)
    def project_bring(name: str):
        return app.projects.bring(name)

    @api.post("/api/projects/{name}/open")
    def project_open(name: str):
        return app.projects.open(name)

    @api.post("/api/projects/{name}/sync")
    def project_sync(name: str):
        return app.projects.sync(name)

    @api.get("/api/index")
    def index_status():
        return app.index.status()

    if reader.is_dir():
        api.mount("/", StaticFiles(directory=reader, html=True))
    else:  # the reader is not built: sources still work
        api.get("/", include_in_schema=False)(lambda: RedirectResponse("/sources"))
    return api
