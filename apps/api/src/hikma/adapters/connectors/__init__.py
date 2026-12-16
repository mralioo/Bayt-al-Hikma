"""The connector registry. A new source kind is one class and one entry here."""

from ...domain.ports import Connector
from .email import EmailConnector
from .folder import FolderConnector
from .rss import RssConnector
from .x_list import XListConnector

CONNECTORS: dict[str, Connector] = {
    c.kind: c for c in (RssConnector(), EmailConnector(), FolderConnector(), XListConnector())
}
