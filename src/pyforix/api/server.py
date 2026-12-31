import asyncio
import errno
import os
import secrets
import socket
import sys
import tempfile
import webbrowser
from pathlib import Path

import uvicorn

from pyforix.analysis.git_history import GitHistory
from pyforix.api.main import STATIC, create_app


def run_local(server: uvicorn.Server, listener: socket.socket) -> None:
    """Use a dedicated loop for this socket-only service."""
    if sys.platform == "win32":
        # A browser reset during Proactor shutdown can strand an ASGI connection.
        # Keep the loop choice local so embedding code retains its own policy.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve(sockets=[listener]))
    else:
        server.run(sockets=[listener])


def serve(port: int, browser: bool, route: str = "", git_file: Path | None = None) -> None:
    if not (STATIC / "index.html").exists():
        raise RuntimeError("Dashboard assets missing. Run npm ci and npm run build in dashboard.")
    ticket = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as directory, socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) != 10048:
                raise
            print(f"Port {port} is busy. Selecting a free loopback port.")
            listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        path = Path(directory) / "launch.html"
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            f.write(
                f'<meta http-equiv="refresh" content="0;url=http://127.0.0.1:{port}/{route}#{ticket}">'
            )
        app = create_app(port, ticket, GitHistory(git_file) if git_file else None)
        print(f"PyForix dashboard http://127.0.0.1:{port}", flush=True)
        print(f"Open the one-time dashboard launcher {path}", flush=True)
        if browser:
            from threading import Timer

            Timer(1, webbrowser.open, args=(path.as_uri(),)).start()
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                access_log=False,
                proxy_headers=False,
                timeout_graceful_shutdown=10,
            )
        )
        run_local(server, listener)
