"""Projects: create one on this node, open it in Obsidian, sync it to the brain, bring one from the brain."""

from ..domain import project
from ..domain.models import HikmaError
from ..domain.ports import ProjectStore


class ProjectService:
    def __init__(self, store: ProjectStore):
        self.store = store

    def _name(self, name: str) -> str:
        try:
            return project.valid_name(name)
        except ValueError as e:
            raise HikmaError(str(e)) from None

    def all(self) -> dict:
        return self.store.all()

    def create(self, name: str) -> dict:
        return self.store.create(self._name(name))

    def bring(self, name: str) -> dict:
        return self.store.bring(self._name(name))

    def open(self, name: str) -> dict:
        return self.store.open(self._name(name))

    def sync(self, name: str) -> dict:
        return self.store.sync(self._name(name))
