"""Serve only the generated static build to a local browser for verification."""

import os
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

root = Path(__file__).resolve().parents[1]
handler = partial(SimpleHTTPRequestHandler, directory=str(root / "demo" / "dist"))
with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        subprocess.run(
            ["node", "node_modules/@playwright/test/cli.js", "test", "demo.spec.ts"],
            cwd=root / "dashboard",
            check=True,
            env={**os.environ, "PYFORIX_DEMO_URL": f"http://127.0.0.1:{server.server_port}"},
        )
    finally:
        server.shutdown()
        thread.join()
