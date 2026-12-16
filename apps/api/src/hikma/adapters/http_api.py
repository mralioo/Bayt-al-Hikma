"""HTTP API and the page that uses it. For this machine only: there is no login."""

from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from madina_usul.web import protect
from pydantic import BaseModel, ConfigDict, Field

from ..application.services import SourceService
from ..domain.models import HikmaError, NotFound
from ..domain.ports import ItemStore

PAGE = Path(__file__).parent.parent / "static" / "index.html"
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


def create_api(sources: SourceService, items: ItemStore) -> FastAPI:
    api = FastAPI(title="Bayt al-Hikma")

    protect(api)

    @api.exception_handler(HikmaError)
    async def show_error(_, error: HikmaError):
        return JSONResponse({"detail": str(error)}, 404 if isinstance(error, NotFound) else 400)

    @api.get("/", include_in_schema=False)
    def page():
        return FileResponse(PAGE)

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

    return api
