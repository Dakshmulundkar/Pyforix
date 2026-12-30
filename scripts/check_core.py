"""Exercise an installed base wheel in an otherwise empty environment."""

import json
import os
import subprocess
import sys
import tempfile
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path


def check(root: Path) -> None:
    for module in ("fastapi", "uvicorn", "pytest", "psutil", "opentelemetry"):
        assert find_spec(module) is None, module

    def run(*args: str, missing: str = "") -> str:
        result = subprocess.run(
            [sys.executable, "-I", "-m", "pyforix", *args],
            cwd=root,
            check=False,
            env=dict(os.environ, PYFORIX_HOME=str(root / "private")),
            text=True,
            capture_output=True,
            timeout=30,
        )
        if missing:
            assert result.returncode and f"pyforix[{missing}]" in result.stderr, result
            assert "Traceback" not in result.stderr
        else:
            assert result.returncode == 0, result
        return result.stdout

    assert run("--version").strip() == version("pyforix")
    (root / "example.py").write_text("balance = 80\nprint(balance)\n")
    assert run("record", "example.py").strip() == "80"
    session = json.loads(run("sessions", "list"))[0]
    assert session["status"] == "completed"
    assert json.loads(run("inspect", session["id"], "--event", "1"))["seq"] == 1
    run("dashboard", "--no-browser", missing="web")
    run("record", "example.py", "--memory", missing="profiling")
    run("flaky", "test_bank.py::test_balance", missing="pytest")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp).resolve())
    print("Core installation passed")
