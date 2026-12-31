"""Exercise an installed all-extras wheel with socket and DNS audit guards in each Python process."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

GUARD = """
import os
import sys

def log(event):
    with open(os.environ['PYFORIX_AUDIT_LOG'], 'a', encoding='ascii') as stream:
        stream.write(event + '\\n')

def guard(event, args):
    if event in ('socket.connect','socket.getaddrinfo','socket.gethostbyname',
                 'socket.gethostbyaddr','socket.getnameinfo','socket.sendto','socket.sendmsg'):
        log(event)
        raise PermissionError('offline test')

sys.addaudithook(guard)
log('ready')
"""


def check(root: Path) -> None:
    audit = root / "attempts.txt"
    hooks = root / "guard"
    hooks.mkdir()
    (hooks / "sitecustomize.py").write_text(GUARD, encoding="utf8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYFORIX_", "PYTEST_"))}
    env.update(
        PYTHONPATH=str(hooks),
        PYFORIX_HOME=str(root / "private"),
        PYFORIX_AUDIT_LOG=str(audit),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
    )

    def run(*args: str, expected: int = 0, child: bool = False) -> str:
        audit.write_text("")
        result = subprocess.run(
            [sys.executable, *args],
            cwd=root,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=90,
        )
        records = audit.read_text().splitlines()
        assert records.count("ready") >= (2 if child else 1), records
        assert set(records) == {"ready"}, records
        assert result.returncode == expected, (args, result.stderr)
        return result.stdout

    def cli(*args: str, expected: int = 0) -> str:
        return run("-m", "pyforix", *args, expected=expected, child=args[0] == "record")

    # Synthetic audit events exercise the guard without sending a packet.
    control = "import sys\nfor name in ('socket.connect','socket.getaddrinfo'):\n try: sys.audit(name)\n except PermissionError: pass"
    subprocess.run([sys.executable, "-c", control], env=env, cwd=root, timeout=30, check=True)
    assert audit.read_text().splitlines() == ["ready", "socket.connect", "socket.getaddrinfo"]
    app = root / "app.py"
    app.write_text("def pay(x):\n    x-=1\n    return x\nassert pay(3)==2\n")
    run("app.py")
    cli("doctor", "--sanitized")
    cli("record", "--source", "app.py")
    first = json.loads(cli("sessions", "list"))[0]["id"]
    cli("inspect", first, "--event", "2")
    cli("case", first, "--output", "sample.pyforix")
    cli("case", first, "--html", "--output", "sample.html")
    cli("import", "sample.pyforix")
    app.write_text("def pay(x):\n    x-=2\n    return x\nassert pay(3)==2\n")
    cli("record", "--source", "app.py", expected=1)
    failed = json.loads(cli("sessions", "list"))[0]["id"]
    cli("compare", first, failed)
    cli("analyze", failed)
    app.write_text("import os\nfor i in range(300):\n    x=i\nos._exit(23)\n")
    cli("record", "app.py", expected=23)
    (root / "test_one.py").write_text("def test_one():\n    assert 1==2\n")
    run(
        "-m",
        "pytest",
        "-q",
        "-p",
        "pyforix.integrations.pytest_plugin",
        "--pyforix",
        "--pyforix-failures-only",
        "test_one.py",
        expected=1,
    )
    print("Offline CLI, recording, comparison, case transfer, recovery and pytest passed")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp).resolve())
