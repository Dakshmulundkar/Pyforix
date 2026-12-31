import shutil
import subprocess
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from pyforix.analysis.git_history import GitHistory
from pyforix.api.main import create_app
from pyforix.cli.main import app
from pyforix.storage.catalog import comparison_choices, sessions


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    if not shutil.which("git"):
        pytest.skip("Local Git executable unavailable")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path / "recordings"))
    monkeypatch.setenv("PYFORIX_PROJECT", "billing")
    monkeypatch.delenv("PYFORIX_COMMIT", raising=False)

    def git(*args):
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=disabled-hooks",
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()

    git("init", "-q")
    folder = tmp_path / "nested"
    folder.mkdir()
    path = folder / "price.py"
    for n in (7, 8):
        path.write_text(f"price={n}\npassword=54321\nlabel='SENSITIVE'\n", encoding="utf8")
        git("add", "nested/price.py")
        git("commit", "-qm", "DO_NOT_SHOW_MESSAGE")
    return path, git


def test_git_controls(repo):
    path, git = repo
    history = GitHistory(path)
    head = git("rev-parse", "HEAD")
    previous = git("rev-parse", "HEAD~1")
    assert history.label() == head
    with pytest.raises(ValueError):
        history.blob("HEAD")
    with pytest.raises(ValueError):
        history.blob("0" * 40)
    run = CliRunner().invoke(app, ["record", "--source", "--git", str(path)])
    assert run.exit_code == 0
    row = sessions()[0]
    assert row["context"]["commit"] == head
    base = "/api/v1/sessions/" + row["id"] + "/git/"
    origin = "http://127.0.0.1:8000"
    with TestClient(create_app(8000, "launch", history), base_url=origin) as client:
        assert client.get("/api/v1/git").status_code == 401
        headers = {"origin": origin, "x-pyforix": "1", "x-ticket": "launch"}
        assert client.post("/api/v1/bootstrap", headers=headers).status_code == 204
        choices = client.get("/api/v1/git")
        assert previous in choices.json()["revisions"]
        assert "DO_NOT_SHOW" not in choices.text
        assert client.get(base + head).json()["lines"] == []
        assert client.get(base + "main").status_code == 422
        diff = client.get(base + previous)
        assert "-price=7" in diff.text and "+price=8" in diff.text
        assert "SENSITIVE" not in diff.text and "54321" not in diff.text
    assert git("rev-parse", "HEAD") == head
    path.write_text("raise AssertionError")
    with pytest.raises(ValueError):
        history.label()
    assert CliRunner().invoke(app, ["record", "--git", str(path)]).exit_code != 0
    assert len(sessions()) == 1


def test_prior_runs_without_git(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path / "data"))
    runner = CliRunner()
    for script, value in [("price.py", 1), ("price.py", 0), ("other.py", 1), ("price.py", 2)]:
        Path(script).write_text(f"total=10/{value}")
        assert runner.invoke(app, ["record", script]).exit_code == int(value == 0)
    newest, other, failed, first = sessions()
    options = comparison_choices(UUID(newest["id"]))
    assert [o["id"] for o in options] == [failed["id"], first["id"], other["id"]]
    assert options[0]["related"] and options[0]["earlier"]
    assert not options[-1]["related"]
    assert not any(o["earlier"] for o in comparison_choices(UUID(first["id"])))
