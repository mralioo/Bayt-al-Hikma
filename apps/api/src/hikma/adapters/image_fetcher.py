"""Pictures from articles and from the vault, as small copies."""

import io
import ipaddress
import socket
import warnings
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from PIL import Image

from ..domain.models import HikmaError

MAX_BYTES = 10_000_000
MIN_SIDE = 64  # smaller ones are icons and tracking pixels
FORMATS = ("JPEG", "PNG", "WEBP", "GIF")


def is_public(host: str) -> bool:
    """A feed can name any address. Never let it reach this machine or the home network."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, None)}
        return bool(found) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)
    except (OSError, ValueError):
        return False


class ImageFetcher:
    def __init__(self, vault: Path, transport: httpx.BaseTransport | None = None, allowed=is_public):
        self.vault, self.transport, self.allowed = vault, transport, allowed

    def get(self, url: str) -> Image.Image:
        raw = self._file(url.removeprefix("vault:")) if url.startswith("vault:") else self._download(url)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                image = Image.open(io.BytesIO(raw), formats=FORMATS)
                if min(image.size) < MIN_SIDE:
                    raise HikmaError("too small")
                image.draft("RGB", (512, 512))
                image = image.convert("RGB")
        except HikmaError:
            raise
        except Exception as e:  # Pillow raises many kinds of errors for damaged files
            raise HikmaError("not a readable picture") from e
        image.thumbnail((512, 512))
        return image

    def _file(self, name: str) -> bytes:
        path = (self.vault / name).resolve()
        if not path.is_relative_to(self.vault.resolve()) or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise HikmaError("no such picture")
        return path.read_bytes()

    def _download(self, url: str) -> bytes:
        try:
            with httpx.Client(transport=self.transport, timeout=20, headers={"User-Agent": "hikma/0.1"}) as http:
                for _ in range(4):
                    parts = urlsplit(url)
                    if parts.scheme not in ("http", "https") or not self.allowed(parts.hostname or ""):
                        raise HikmaError("address not allowed")
                    with http.stream("GET", url) as answer:
                        if answer.is_redirect:
                            url = urljoin(url, answer.headers.get("location", ""))
                            continue
                        answer.raise_for_status()
                        raw = b""
                        for part in answer.iter_bytes():
                            raw += part
                            if len(raw) > MAX_BYTES:
                                raise HikmaError("too large")
                        return raw
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            raise HikmaError(f"could not load the picture: {type(e).__name__}") from e
        raise HikmaError("too many redirects")
