import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from pyforix import Recorder
from pyforix.analysis.investigate import lineage
from pyforix.analysis.values import explain
from pyforix.api.main import create_app
from pyforix.cli.main import app
from pyforix.config import load_config
from pyforix.project import profile_edit, project
from pyforix.reporting.case import evidence
from pyforix.storage.catalog import delete, folder_for, sessions
from pyforix.storage.database import reader
from pyforix.storage.portable import import_json


@pytest.fixture(autouse=True)
def project_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path / "recordings"))
    monkeypatch.delenv("PYFORIX_MODE", raising=False)


def test_profile():
    path = Path("pyforix.toml")
    path.write_bytes(
        b"\xef\xbb\xbf[recording]\r\ncapture_source = false # keep\r\n[privacy]\r\nexclude_variables=['client']\r\n"
    )
    before = project()
    profile_edit("source", before["revision"], True)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert b"true # keep\r\n" in path.read_bytes()
    assert load_config(path).exclude_variables == ("client",)
    with pytest.raises(ValueError):
        profile_edit("private", before["revision"], True)
    with patch("os.replace", side_effect=OSError), pytest.raises(OSError):
        profile_edit("private", project()["revision"], True)
    assert project()["source"]


def test_setup():
    runner = CliRunner()
    assert runner.invoke(app, ["init", "--profile", "private", "--yes"]).exit_code == 0
    assert not project()["variables"]
    result = runner.invoke(app, ["doctor", "--sanitized"])
    assert result.exit_code == 0 and str(Path.cwd()) not in result.stdout


@pytest.mark.parametrize("verbose", [True, False])
def test_cli(verbose):
    Path("fail.py").write_text("raise RuntimeError('HIDDEN_MESSAGE')")
    profile_edit("standard" if verbose else "source", project()["revision"], True)
    args = ["--verbose", "--source"] if verbose else ["--no-source"]
    result = subprocess.run(
        [sys.executable, "-m", "pyforix", "record", *args, "fail.py"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 1
    assert ("HIDDEN_MESSAGE" in result.stderr) == verbose
    assert ("Traceback" in result.stderr) == verbose
    assert "fail.py" in result.stderr and "Recording saved locally" in result.stderr
    assert json.loads(sessions()[0]["config_json"])["capture_source"] == verbose


def run(code, source=True):
    path = Path.cwd() / "customer_private.py"
    path.write_text(code, encoding="utf8")
    with Recorder(root=Path.cwd(), capture_source=source) as rec:
        import runpy

        runpy.run_path(str(path))
    return folder_for(rec.session_id)


def test_direct_and_export():
    folder = run(
        "def double(amount):\n    total=amount*2\n    return total\nprice=3\nanswer=double(price)\nlabel='NEVER_SHARE'\n"
    )
    trail = lineage(folder, "f1", "answer", 99)
    assert [(n["name"], n["frame"]) for n in trail] == [
        ("answer", "f1"),
        ("total", "f2"),
        ("amount", "f2"),
        ("price", "f1"),
    ]
    with reader(folder) as db:
        start, end = db.execute(
            "SELECT entered_seq,exited_seq FROM frames WHERE id='f2'"
        ).fetchone()
    raw, preview = evidence(folder, start, end)
    assert preview["bytes"] == len(raw)
    assert b"customer_private" not in raw and b"price" not in raw
    assert folder_for(import_json(raw)).exists()
    with pytest.raises(ValueError):
        import_json(raw.replace(b"double", b"triple"))
    with pytest.raises(ValueError):
        evidence(folder, start + 1, end)
    html, _ = evidence(folder, report=True)
    assert b"NEVER_SHARE" not in html and b"customer_private" not in html
    assert b"&lt;module&gt;" in html and b'href="#e2"' in html


@pytest.mark.parametrize(
    ("change", "good", "bad"),
    [
        ("x-=2", "x-=2", "x-=3"),
        ("x+=2", "x+=3", "x-=3"),
        ("x=100", "x*=1.05", "x*=1.5"),
        ("x=20", "x//=4", "x/=4"),
        ("x=1", "x<<=1", "x>>=1"),
        ("x=20", "x%=3", "x%=4"),
        ("x=8", "x=-x", "x=abs(x)"),
        ("x=3", "x**=2", "x*=2"),
        ("x=8", "x-=2", "x-=2\n    x-=2"),
        ("x=8", "x+=1", "x+=1\n    x+=1"),
        ("x=4", "x*=2", "x*=2\n    x*=2"),
        ("x=12", "x//=2", "x//=2\n    x//=2"),
        ("x=1", "x=True", "x=False"),
        ("x=1", "x=None", "x=0"),
        ("x=5", "x=x>3", "x=x<3"),
        ("x=0", "x=0.01", "x=0.1"),
        ("x=4", "x=x|1", "x=x&1"),
        ("x=2", "x+=4", "x=0"),
        ("x=9", "x=round(x/2)", "x=x/2"),
        ("x=32", "x-=8", "x-=16"),
    ],
)
def test_divergence(change, good, bad):
    def fixture(op):
        return run(f"def calc(x):\n    {change}\n    {op}\n    return x\ncalc(10)\n")

    baseline = fixture(good)
    candidate = fixture(bad)
    result = explain(candidate, "f2", "x", baseline)
    if bad == "x=abs(x)":
        assert result["first"] is None
        assert result["issues"] == ["Candidate ends before the next baseline change"]
        return
    assert not result["issues"]
    assert result["first"] == result["points"][-1]["seq"]
    assert result["points"][-1]["line"] == 3 + bad.count("\n")


def test_abstain():
    a = run("def f(x):\n    x+=1\nf(1)\n")
    b = run("def f(x):\n    x+=1\nf(2)\n", False)
    assert "Different recorded inputs" in explain(b, "f2", "x", a)["issues"]
    assert not explain(b, "f2", "x", a)["first"]
    assert lineage(b, "f2", "x", 99)[0]["basis"] == "observed change"


def test_protected_settings_and_preferences():
    folder = run("x=1")
    origin = "http://127.0.0.1:8000"
    headers = {"origin": origin, "x-pyforix": "1", "x-ticket": "ticket"}
    path = "/api/v1/project"
    with TestClient(create_app(8000, "ticket"), base_url=origin) as c:
        assert c.get(path).status_code == 401
        assert c.post("/api/v1/bootstrap", headers=headers).status_code == 204
        data = {
            "profile": "source",
            "revision": c.get(path).json()["revision"],
            "events": 1000,
            "budget": 2**22,
        }
        assert c.post(path, json=data).status_code == 403
        assert c.post(path, headers=headers, json={**data, "path": "elsewhere"}).status_code == 422
        assert c.post(path, headers=headers, json=data).json()["source"]
        assert c.post(path, headers=headers, json=data).status_code == 409
        pref = f"/api/v1/sessions/{folder.name}/preferences"
        assert c.post(pref, headers=headers, json={"pins": [1], "watches": []}).status_code == 200
        assert c.get(pref).json()["pins"] == [1]
    delete(folder.name)
    assert not folder.exists()


def test_project_search(monkeypatch):
    monkeypatch.setenv("PYFORIX_PROJECT", "books")
    folder = run("x=1")
    output = CliRunner().invoke(app, ["sessions", "search", "--project-label", "books"])
    assert json.loads(output.stdout)[0]["id"] == folder.name
    assert (
        CliRunner()
        .invoke(
            app, ["sessions", "search", "--project-label", "other", "--reviewed-pass", folder.name]
        )
        .exit_code
        != 0
    )


def test_redirected_configuration():
    victim = Path("other.toml")
    victim.write_text("[recording]")
    try:
        Path("pyforix.toml").symlink_to(victim)
    except OSError:
        pytest.skip("link creation unavailable")
    with pytest.raises(ValueError):
        project()


def test_disabled_network():
    with (
        patch(
            "socket.socket.connect", side_effect=AssertionError("outbound connection")
        ) as connect,
        patch("socket.getaddrinfo", side_effect=AssertionError("dns")) as dns,
    ):
        folder = run("x=3")
        explain(folder, "f1", "x")
        raw, _ = evidence(folder)
        imported = import_json(raw)
        evidence(folder_for(imported), report=True)
        connect.assert_not_called()
        dns.assert_not_called()


def test_demo_isolated(monkeypatch):
    monkeypatch.setenv("PYFORIX_PROJECT", "private")
    with patch("pyforix.cli.main.subprocess.run") as command:

        def simulate(argv, **kwargs):
            path = Path(kwargs["cwd"])
            assert kwargs["env"]["PYFORIX_HOME"] == str(path)
            assert "PYFORIX_PROJECT" not in kwargs["env"]
            if argv[-1].endswith(".py"):
                assert (path / argv[-1]).read_text() == (
                    Path(__file__).resolve().parents[2] / "examples/banking" / argv[-1]
                ).read_text()
            return subprocess.CompletedProcess(argv, int(argv[-1] == "buggy.py"))

        command.side_effect = simulate
        assert CliRunner().invoke(app, ["demo", "--no-browser"]).exit_code == 0
        assert command.call_count == 3
