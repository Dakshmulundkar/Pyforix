"""Exercise the local production bundle with a private recording."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

from pyforix.analysis.git_history import GitHistory
from pyforix.api.main import create_app
from pyforix.api.server import run_local

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
    os.environ["PYFORIX_HOME"] = tmp
    if "--trials" in sys.argv:
        Path(tmp, "test_trial.py").write_text(
            "import os\nfrom pyforix import invariant\n"
            "def test_trial():\n    assert os.environ['PYTHONHASHSEED'] == '1'\n"
        )
        subprocess.run(
            [sys.executable, "-m", "pyforix", "flaky", "test_trial.py::test_trial", "--runs", "2"],
            cwd=tmp,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        Path(tmp, "rules.py").write_text(
            "from pyforix import Recorder, invariant\n"
            "@invariant(name='nonnegative')\ndef valid(n): return n >= 0\n"
            "with Recorder(flight_events=20) as rec:\n    rec.check(valid, -1)\n"
        )
        subprocess.run([sys.executable, "rules.py"], cwd=tmp, check=True)
    if "--large" in sys.argv:
        Path(tmp, "counter.py").write_text("value=0\nwhile value<50000:\n    value+=1\n")
        os.environ["PYFORIX_HOME"] = tmp
        os.environ["PYFORIX_LARGE"] = "1"
        subprocess.run(
            [sys.executable, "-m", "pyforix", "record", "counter.py"], cwd=tmp, check=True
        )
    Path(tmp, "pyforix.toml").write_text("[recording]\ncapture_source=true")
    os.environ["PYFORIX_HOME"] = tmp
    subprocess.run(
        [sys.executable, "-m", "pyforix", "record", root / "examples/banking/fixed.py", "--memory"],
        cwd=tmp,
        check=True,
    )
    history = None
    if "--history" in sys.argv:
        history = GitHistory(root / "examples/banking/buggy.py")
        Path(tmp, "buggy.py").write_bytes((root / "examples/banking/fixed.py").read_bytes())
        subprocess.run(
            [sys.executable, "-m", "pyforix", "record", "buggy.py", "--memory"], cwd=tmp, check=True
        )
    result = subprocess.run(
        [sys.executable, "-m", "pyforix", "record", root / "examples/banking/buggy.py", "--memory"],
        cwd=tmp,
        check=False,
    )
    assert result.returncode == 1
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    ticket = secrets.token_urlsafe(32)
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(port, ticket, history),
            log_level="error",
            timeout_keep_alive=2,
            timeout_graceful_shutdown=10,
        )
    )
    thread = threading.Thread(target=run_local, args=(server, sock), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("Test dashboard did not start")
            time.sleep(0.05)
        subprocess.run(
            [
                "node",
                "node_modules/@playwright/test/cli.js",
                "test",
                "history.spec.ts"
                if history
                else "trials.spec.ts"
                if "--trials" in sys.argv
                else "explorer.spec.ts",
            ],
            cwd=root / "dashboard",
            check=True,
            timeout=120,
            env={**os.environ, "PYFORIX_TEST_URL": f"http://127.0.0.1:{port}/#{ticket}"},
        )
    finally:
        server.should_exit = True
        thread.join(timeout=20)
        if thread.is_alive():
            raise RuntimeError("Test dashboard did not shut down within 20 seconds")
        if server.server_state.connections or server.server_state.tasks:
            raise RuntimeError("Test dashboard left connections or tasks behind")
