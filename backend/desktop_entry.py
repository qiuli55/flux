"""Desktop backend entry: migrate the selected database, then serve on loopback."""

from __future__ import annotations

import argparse
import os
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")

    # Environment is supplied by the desktop host before importing Flux settings.
    from alembic import command
    from alembic.config import Config

    migrations = Path(__file__).resolve().parent / "migrations"
    config = Config()
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")

    import sys
    import threading

    import uvicorn

    from flux.main import create_app

    server = uvicorn.Server(
        uvicorn.Config(
            create_app(),
            host="127.0.0.1",
            port=args.port,
            log_level=os.environ.get("FLUX_LOG_LEVEL", "info").lower(),
            proxy_headers=False,
        )
    )

    def watch_parent() -> None:
        # EOF also means the desktop process disappeared; do not leave an orphan server.
        if sys.stdin is not None:
            sys.stdin.readline()
            server.should_exit = True

    threading.Thread(target=watch_parent, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
