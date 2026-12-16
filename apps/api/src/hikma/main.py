"""hikma serve | worker | ingest"""

import argparse
import logging
import time
from datetime import UTC, datetime

from .bootstrap import build


def main() -> None:
    p = argparse.ArgumentParser(prog="hikma")
    sub = p.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="API and web page")
    serve.add_argument("--port", type=int, default=8020)
    sub.add_parser("worker", help="fetch sources when they are due")
    sub.add_parser("ingest", help="fetch every enabled source once, now")
    a = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = build()
    if a.command == "serve":
        from madina_usul.web import serve as run_server

        from .adapters.http_api import create_api

        run_server(create_api(app.sources, app.items), a.port)
    elif a.command == "worker":
        while True:
            try:
                app.ingest.run_due(datetime.now(UTC))
            except Exception:
                logging.getLogger("hikma").exception("worker round failed")
            time.sleep(5)
    else:
        for source in app.ingest.sources.all():
            if source.enabled:
                app.ingest.run(source)


if __name__ == "__main__":
    main()
