import hashlib
import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pyforix import Recorder, trace
from pyforix.cli.main import app
from pyforix.recording.serializer import encode
from pyforix.replay.engine import Replay
from pyforix.storage.catalog import folder_for, sessions
from pyforix.storage.database import reader
from pyforix.storage.portable import MAX_BYTES, export_json, import_json


def addition(value):
    result = value + 2
    return result


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent, functions=["addition"]) as rec:
        assert addition(4) == 6
    return rec.session_id


def test_sdk_and_navigation(session):
    replay = Replay(folder_for(session))
    assert replay.at(3)["frames"]["f1"]["locals"]["result"]["value"] == 6
    assert replay.at(3)["stack"] == ["f1"]
    replay.at(3)["stack"].clear()
    assert replay.at(3)["stack"] == ["f1"]
    assert replay.move(3, "back") == 2 and replay.move(2, "over") == 3
    assert replay.history("f1", "result")[0]["scalar_number"] == 6
    assert replay.move(1, "exception") is None
    runner = CliRunner()
    for args in (
        ["sessions", "list"],
        ["sessions", "show", session],
        ["history", session, "f1", "result"],
        ["inspect", session, "--event", "3"],
    ):
        assert json.loads(runner.invoke(app, args).stdout)
    assert runner.invoke(app, ["sessions", "delete", session, "--yes"]).exit_code == 0
    assert not sessions()


def test_decorator_and_failure(session):
    old = sys.gettrace()
    decorated = trace(root=Path(__file__).parent, mode="lightweight")(addition)
    assert decorated.__name__ == "addition" and decorated(2) == 4
    with reader(folder_for(sessions()[0]["id"])) as db:
        assert not db.execute("SELECT 1 FROM events WHERE event_type='LINE'").fetchone()
    with pytest.raises(ZeroDivisionError), Recorder(root=Path(__file__).parent):
        with pytest.raises(RuntimeError), Recorder():
            pass
        _ = 1 / 0
    assert sys.gettrace() is old and sessions()[0]["status"] == "failed"


def test_portability(session):
    raw = export_json(folder_for(session))
    new = import_json(raw)
    assert (
        session != new and Replay(folder_for(new)).history("f1", "result")[0]["scalar_number"] == 6
    )
    doc = json.loads(raw)
    doc["payload"][2][0][4] = "../unsafe.py"
    doc["sha256"] = hashlib.sha256(encode(doc["payload"])).hexdigest()
    for invalid in (b"PK", b"SQLite format 3", b"x" * (MAX_BYTES + 1), raw[:-5], encode(doc)):
        with pytest.raises(ValueError):
            import_json(invalid)
    assert len(sessions()) == 2


def test_cli_formats_and_private_transfer(session, tmp_path, monkeypatch):
    import pyforix.storage.portable as transfer

    runner = CliRunner()
    path = tmp_path / "private.json"
    assert (
        runner.invoke(
            app, ["export", session, "--format", "json", "--sanitize", "--output", str(path)]
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["analyze", session, "--format", "json"]).exit_code == 0
    assert runner.invoke(app, ["compare", session, session, "--format", "json"]).exit_code == 0
    assert runner.invoke(app, ["compare", session, session, "--test", "unrelated"]).exit_code == 1
    assert (
        runner.invoke(app, ["export", session, "--format", "sql", "--output", str(path)]).exit_code
        == 2
    )
    assert runner.invoke(app, ["dashboard", "--host", "0.0.0.0", "--no-browser"]).exit_code == 2
    raw = path.read_bytes()
    with pytest.raises(ValueError):
        import_json(b'{"payload":null,' + raw[1:])

    def fail(folder, status, events):
        (folder / "recording.sqlite3").write_bytes(b"failed")
        raise OSError("write failure")

    monkeypatch.setattr(transfer, "persist", fail)
    with pytest.raises(OSError):
        import_json(raw)
    assert [f.name for f in (tmp_path / "sessions").iterdir()] == [session]


def test_opt_in_globals(tmp_path, monkeypatch):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    monkeypatch.setitem(globals(), "PROJECT_LIMIT", 42)
    monkeypatch.setitem(globals(), "API_KEY", "CANARY")
    with Recorder(
        root=Path(__file__).parent,
        capture_globals=True,
        functions=["addition"],
        max_collection_items=200,
    ) as rec:
        assert addition(10) == 12
    frame = Replay(folder_for(rec.session_id)).at(1)["frames"]["f1"]["locals"]
    assert frame["global:PROJECT_LIMIT"]["value"] == 42
    assert frame["global:API_KEY"]["type"] == "redacted" and frame["value"]["value"] == 10
    assert b"CANARY" not in (folder_for(rec.session_id) / "recording.sqlite3").read_bytes()
