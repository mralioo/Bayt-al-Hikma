"""HTTP API and the page that uses it. For this machine only: there is no login."""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from madina_usul.web import protect
from pydantic import BaseModel, ConfigDict, Field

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

    @api.get("/api/index")
    def index_status():
        return app.index.status()

    if reader.is_dir():
        api.mount("/", StaticFiles(directory=reader, html=True))
    else:  # the reader is not built: sources still work
        api.get("/", include_in_schema=False)(lambda: RedirectResponse("/sources"))
    return api
