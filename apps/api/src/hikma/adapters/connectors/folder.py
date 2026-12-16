import os
import re
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from ...application.pipeline import html_to_markdown
from ...domain.models import HikmaError, Item

MAX_BYTES = 1_000_000


def local_path(text: str) -> Path:
    """Accept Linux paths and, under WSL, Windows paths such as C:\\Users\\me\\Notes."""
    text = text.strip().strip('"')
    if m := re.match(r"^([A-Za-z]):[\\/]*(.*)$", text):
        text = f"/mnt/{m[1].lower()}/" + m[2].replace("\\", "/")
    return Path(text).expanduser()


class FolderConnector:
    kind = "folder"
    label = "Folder (Obsidian, Drive export, clips)"
    help = "Reads notes where they are and never changes them. Windows paths such as C:\\Users\\me\\Notes work."
    private_by_default = True
    interval_minutes = 15
    cost_per_item_usd = 0.0

    class Config(BaseModel):
        path: str = Field(title="Folder path", min_length=1)
        extensions: str = Field("md, txt, html", title="File types")
        exclude: str = Field("", title="Skip folders", description="Names separated by commas, e.g. 99_Templates")

    def uri(self, config) -> str:
        return local_path(config.path).as_uri() if local_path(config.path).is_absolute() else config.path

    def fetch(self, config, limit):
        root = local_path(config.path)
        if not root.is_absolute():
            raise HikmaError("give the full folder path")
        if not root.is_dir():
            raise HikmaError(f"no folder at {root}")
        endings = {"." + e.strip().lower().lstrip(".") for e in config.extensions.split(",") if e.strip()}
        skip = {e.strip() for e in config.exclude.split(",") if e.strip()}
        files = []
        for folder, subfolders, names in os.walk(root):  # does not follow links to other folders
            subfolders[:] = [d for d in subfolders if not d.startswith(".") and d not in skip]
            for name in names:
                path = Path(folder, name)
                if name.startswith(".") or path.suffix.lower() not in endings or path.is_symlink():
                    continue
                try:
                    info = path.stat()
                except OSError:
                    continue
                if info.st_size <= MAX_BYTES:
                    files.append((info.st_mtime, path))
        files.sort(reverse=True)
        items = []
        for mtime, path in files[:limit]:
            try:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
            if path.suffix.lower() in (".html", ".htm"):
                text = html_to_markdown(text)
            items.append(Item(
                external_id=path.relative_to(root).as_posix(), title=path.stem, text=text,
                published=datetime.fromtimestamp(mtime, UTC),
            ))
        return items
