"""Check a plain installed wheel outside the checkout, without frontend tooling."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

BIN = Path(sys.executable).parent
CLI = BIN / ("pyforix.exe" if os.name == "nt" else "pyforix")
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def check(root: Path) -> None:
    env = dict(os.environ, PYFORIX_HOME=str(root / "data"), PATH=str(BIN), PYTHONPATH="")

    def run(*args: str, expected: int = 0) -> str:
        result = subprocess.run(
            [CLI, *args], check=False, cwd=root, env=env, capture_output=True, text=True, timeout=90
        )
        assert result.returncode == expected, (args, result.stdout, result.stderr)
        return result.stdout

    print(run("--version").strip())
    assert "dashboard" in run("--help")
    app = root / "app.py"
    app.write_bytes((EXAMPLES / "exception/quantity.py").read_bytes())
    run("record", "app.py", expected=1)
    sid = json.loads(run("sessions", "list"))[0]["id"]
    assert json.loads(run("sessions", "show", sid))["status"] == "failed"
    findings = json.loads(run("analyze", sid))
    hit = next(f for f in findings if any(c["name"] == "quantity" for c in f["candidates"]))
    assert hit["exception"] == "ZeroDivisionError"
    state = json.loads(run("inspect", sid, "--event", str(hit["seq"])))
    values = state["frames"][state["frame_id"]]["locals"]
    assert [values[k]["value"] for k in ("price", "quantity", "total")] == [500, 0, 1500]
    assert len(state["stack"]) == 2
    run("export", sid, "--format", "json")
    run("export", sid, "--format", "json", "--sanitize", "--output", "shared.json")
    assert (root / f"{sid}.pyforix").read_bytes() == (root / "shared.json").read_bytes()
    copy = run("import", f"{sid}.pyforix").strip()
    assert copy != sid
    run("sessions", "delete", copy, "--yes")
    app.write_text("def total(n): return n*2\nprint(total(3))\n")
    for args in (
        ["--module", "app"],
        ["app.py", "--flight-recorder"],
        ["app.py", "--memory"],
        ["app.py", "--max-events", "100000"],
        *[["app.py", "--mode", m] for m in ("standard", "deep", "lightweight")],
    ):
        assert run("record", *args).strip() == "6"
    test = root / "test_bank.py"
    test.write_text(
        "def withdraw(balance, amount):\n    balance -= amount\n    balance -= amount\n    return balance\n\ndef test_withdraw():\n    assert withdraw(10000, 2000) == 8000\n"
    )
    for extra in ([], ["--pyforix-failures-only"]):
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--pyforix", *extra],
            check=False,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 1 and "6000" in result.stdout, result.stdout
        failed = json.loads(run("sessions", "list"))[0]["id"]
        assert "duplicate deduction" in run("analyze", failed)
    assert (
        json.loads(run("flaky", "test_bank.py::test_withdraw", "--runs", "2"))["counts"]["failed"]
        == 2
    )
    print("CLI, replay, transfers, pytest and trial checks passed")
    with socket.socket() as busy, (root / "server.log").open("w") as log:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        # Interrupt the actual interpreter on stdin closure. Terminating a Windows
        # venv launcher alone can leave the child holding the log open.
        launch = """
import _thread
import runpy
import sys
import threading

def stop_on_eof():
    sys.stdin.buffer.read(1)
    _thread.interrupt_main()

threading.Thread(target=stop_on_eof, daemon=True).start()
runpy.run_module("pyforix", run_name="__main__")
"""
        server = subprocess.Popen(
            [sys.executable, "-c", launch, "dashboard", "--port", str(port), "--no-browser"],
            cwd=root,
            env=env,
            stdin=subprocess.PIPE,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(100):
                output = (root / "server.log").read_text()
                if "one-time dashboard launcher" in output:
                    break
                time.sleep(0.1)
            assert "is busy" in output
            url = output.split("PyForix dashboard ")[1].splitlines()[0]
            assert url.startswith("http://127.0.0.1:") and url != f"http://127.0.0.1:{port}"
            with build_opener(ProxyHandler({})).open(url, timeout=10) as page:
                assert b"/assets/" in page.read()
            print("Bundled dashboard and loopback port fallback passed")
        finally:
            try:
                server.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
                raise
        assert "Application shutdown complete" in (root / "server.log").read_text()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp).resolve())
