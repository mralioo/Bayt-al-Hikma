"""Vectors, computed on this machine. Nothing is sent anywhere; only the models are downloaded, once."""

import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

from ..domain.models import HikmaError

log = logging.getLogger("hikma")
# Both understand about 50 languages or more, so a German question finds an English text.
TEXT = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
IMAGE = "google/siglip2-base-patch16-224"
THREADS = 4  # leave the rest of the machine alone
IDLE_SECONDS = 600


class LocalEmbedder:
    name = f"{TEXT}+{IMAGE}"

    def __init__(self, cache: Path):
        self.cache = cache
        self._models: dict[str, object] = {}
        self._locks = {k: threading.Lock() for k in ("text", "image", "image_query")}
        self._loading: set[str] = set()
        self._used, self._timer = 0.0, None
        self.error = ""

    def ready(self, part: str) -> bool:
        return part in self._models

    def warm(self, part: str) -> None:
        """Load a model in the background."""
        if part in self._models or part in self._loading:
            return
        self._loading.add(part)

        def load():
            try:
                with self._locks[part]:
                    self._model(part)
            except HikmaError as e:
                log.warning("%s", e)
            finally:
                self._loading.discard(part)

        threading.Thread(target=load, daemon=True).start()

    def texts(self, texts: list[str]) -> np.ndarray:
        return self._embed("text", texts)

    def images(self, images: list) -> np.ndarray:
        return self._embed("image", images)

    def image_query(self, text: str) -> np.ndarray:
        return self._embed("image_query", [text])[0]

    def _embed(self, part: str, things: list) -> np.ndarray:
        with self._locks[part]:
            found = np.array(list(self._model(part).embed(things, batch_size=4)), dtype=np.float32)
        return found / np.maximum(np.linalg.norm(found, axis=1, keepdims=True), 1e-9)

    def _model(self, part: str):
        self._used = time.monotonic()
        if part not in self._models:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            from fastembed import ImageEmbedding, TextEmbedding
            from loguru import logger

            logger.disable("fastembed")  # it reports a model that is not downloaded yet as an error

            kind, model = {"text": (TextEmbedding, TEXT), "image": (ImageEmbedding, IMAGE), "image_query": (TextEmbedding, IMAGE)}[part]
            options = {"cache_dir": str(self.cache), "threads": THREADS}
            try:
                try:
                    self._models[part] = kind(model, local_files_only=True, **options)
                except Exception:  # not downloaded yet
                    log.info("downloading %s", model)
                    self._models[part] = kind(model, **options)
                self.error = ""
            except Exception as e:
                self.error = f"could not load the model {model}: {type(e).__name__}"
                raise HikmaError(self.error) from e
            self._watch()
        return self._models[part]

    def _watch(self) -> None:
        """Free the memory, up to 2 GB, when nobody searches for a while."""
        if self._timer is None:
            self._timer = threading.Timer(IDLE_SECONDS, self._release)
            self._timer.daemon = True
            self._timer.start()

    def _release(self) -> None:
        self._timer = None
        if time.monotonic() - self._used >= IDLE_SECONDS:
            self._models.clear()
        elif self._models:
            self._watch()
