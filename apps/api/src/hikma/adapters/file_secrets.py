"""Secrets in one file only the user can read, outside the vault and the repo."""

import json
import os
from pathlib import Path


class FileSecrets:
    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> dict[str, dict[str, str]]:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    def get(self, source_id: str) -> dict[str, str]:
        return self._read().get(source_id, {})

    def set(self, source_id: str, values: dict[str, str]) -> None:
        if values:
            self._write(self._read() | {source_id: values})

    def remove(self, source_id: str) -> None:
        data = self._read()
        if data.pop(source_id, None) is not None:
            self._write(data)
