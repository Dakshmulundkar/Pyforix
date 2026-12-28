import json
import os
import sqlite3
import subprocess
import sys
from dataclasses import replace
from threading import Event as Signal
from uuid import uuid4

import pytest

from pyforix.config import RecordingConfig
from pyforix.models import Event
from pyforix.recording.recorder import Recorder
from pyforix.recording.writer import Writer
from pyforix.storage.database import DATABASE, migrate, reader, recover
from pyforix.storage.repository import StateUnavailable, state_at

CALL = Event(
    "CALL",
    "call_entry",
    "f1",
    None,
    "example.py",
    "run",
    1,
    None,
    "complete",
    None,
    (),
    b'{"x":{"type":"null"}}',
)
LINE = replace(CALL, event_type="LINE", phase="before_line", line=2)


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / str(uuid4())
    path.mkdir()
    return path.resolve()


def test_migration():
    db = sqlite3.connect(":memory:")
    try:
        migrate(db)
        migrate(db)
        assert db.execute("SELECT version FROM schema_meta").fetchall() == [(1,), (2,), (3,), (4,)]
        db.execute("UPDATE schema_meta SET version=99 WHERE version=2")
        with pytest.raises(ValueError):
            migrate(db)
    finally:
        db.close()


def test_frames_gap_and_changes(folder):
    rec = Recorder(folder, RecordingConfig(checkpoint_interval=3), "script")
    child = replace(CALL, frame_id="f2", parent_frame_id="f1")
    events = [
        CALL,
        child,
        replace(child, event_type="RETURN", phase="return_observed"),
        replace(LINE, locals_json=b"{}"),
        replace(LINE, locals_json=b"{}", capture_status="capture_error", scope_complete=False),
        LINE,
        replace(LINE, locals_json=b"{}", scope_complete=False, capture_status="frame_limit"),
    ]
    for event in events:
        rec.observe(event)
    rec.finish("completed", 0)
    with reader(folder) as db:
        assert [r[0] for r in db.execute("SELECT seq FROM checkpoints ORDER BY seq")] == [1, 3, 6]
        assert set(state_at(db, 3)) == {"f1", "f2"}
        assert state_at(db, 3)["f2"]["returning"]
        assert set(state_at(db, 4)) == {"f1"}
        assert state_at(db, 4)["f1"]["locals"] == {}
        assert state_at(db, 6)["f1"]["locals"]["x"] == {"type": "null"}
        assert db.execute("SELECT gap_count FROM sessions").fetchone()[0] == 1
        assert [
            r[0]
            for r in db.execute(
                "SELECT operation FROM variable_changes WHERE frame_id='f1' ORDER BY seq"
            )
        ] == ["create", "delete", "observed", "unobserved"]
        for n in (0, 5, 8, 9):
            with pytest.raises(StateUnavailable):
                state_at(db, n)
        with pytest.raises(sqlite3.OperationalError):
            db.execute("DELETE FROM events")
    assert recover(folder)["status"] == "completed"


def test_queue_and_live_snapshot(folder, monkeypatch):
    entered = Signal()
    release = Signal()
    original = Writer.commit

    def pause(self, db, batch):
        entered.set()
        assert release.wait(5)
        original(self, db, batch)

    monkeypatch.setattr(Writer, "commit", pause)
    rec = Recorder(folder, RecordingConfig(queue_capacity=1), "script")
    rec.observe(CALL)
    try:
        assert entered.wait(5)
        rec.observe(LINE)
        assert rec.writer.pending.full()
        with pytest.raises(OSError):
            recover(folder)
        with reader(folder) as db:
            assert db.execute("SELECT last_committed_seq FROM sessions").fetchone()[0] == 0
            release.set()
            rec.observe(LINE)
            rec.finish("completed", 0)
            assert db.execute("SELECT count(*) FROM events").fetchone()[0] == 0
    finally:
        release.set()
        if rec.writer.thread.is_alive():
            rec.finish("interrupted", 1)
    with reader(folder) as db:
        assert tuple(
            db.execute(
                "SELECT queue_peak,last_committed_seq,dropped_events FROM sessions"
            ).fetchone()
        ) == (1, 4, 0)


def test_writer_fault_rolls_back_batch(folder, monkeypatch):
    rec = Recorder(folder, RecordingConfig(), "script")
    original = rec.writer.history.append

    def failure(db, item):
        original(db, item)
        if item.seq == 2:
            raise sqlite3.OperationalError("CANARY")

    monkeypatch.setattr(rec.writer.history, "append", failure)
    rec.observe(CALL)
    rec.observe(LINE)
    rec.finish("completed", 0)
    with reader(folder) as db:
        assert tuple(
            db.execute("SELECT status,last_committed_seq,dropped_events FROM sessions").fetchone()
        ) == ("interrupted", 0, 2)
        assert db.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == 0
    assert b"CANARY" not in (folder / "manifest.json").read_bytes()


def test_sqlite_full(folder):
    budget = 512 * 1024
    rec = Recorder(
        folder, RecordingConfig(max_session_bytes=budget, checkpoint_interval=1), "script"
    )
    rec.observe(CALL)
    for _ in range(600):
        rec.observe(
            replace(
                LINE, locals_json=json.dumps({"z": {"type": "str", "value": "x" * 2000}}).encode()
            )
        )
    rec.finish("completed", 0)
    with reader(folder) as db:
        row = db.execute("SELECT * FROM sessions").fetchone()
        assert row["status"] == "limited" and row["reason"] == "session_bytes_limit"
        assert row["last_committed_seq"] == db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert row["dropped_events"] > 0 and row["outcome"] == "completed"
    assert sum(p.stat().st_size for p in folder.iterdir()) <= budget


def test_hard_exit_recovers_committed_prefix(tmp_path):
    (tmp_path / "app.py").write_text(
        "import os,time\nfor i in range(400):\n    x=i\ntime.sleep(0.25)\nos._exit(23)\n"
    )
    run = subprocess.run(
        [sys.executable, "-m", "pyforix", "record", "app.py"],
        cwd=tmp_path,
        env={**os.environ, "PYFORIX_HOME": str(tmp_path)},
        timeout=20,
        capture_output=True,
        check=False,
    )
    assert run.returncode == 23, run.stderr
    folder = next(tmp_path.rglob(DATABASE)).parent.resolve()
    with reader(folder) as db:
        session = db.execute("SELECT * FROM sessions").fetchone()
        assert session["status"] == "interrupted" and session["exit_code"] == 23
        seq = session["last_committed_seq"]
        assert seq >= 256 and seq == db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert state_at(db, seq)["f1"]["locals"]["i"]["type"] == "int"
    assert recover(folder)["last_committed_seq"] == seq


def test_unsupported_codec(folder):
    rec = Recorder(folder, RecordingConfig(), "script")
    rec.observe(CALL)
    rec.finish("completed", 0)
    db = sqlite3.connect(folder / DATABASE)
    with db:
        db.execute("UPDATE checkpoints SET codec='future'")
    db.close()
    with reader(folder) as db, pytest.raises(StateUnavailable):
        state_at(db, 1)


def test_manual_recovery(folder, monkeypatch):
    from typer.testing import CliRunner

    from pyforix.cli.main import app

    monkeypatch.setattr("pyforix.cli.main.session_root", lambda: folder.parent)
    rec = Recorder(folder, RecordingConfig(), "script")
    rec.observe(CALL)
    rec.finish("completed", 0)
    db = sqlite3.connect(folder / DATABASE)
    with db:
        db.execute("UPDATE sessions SET status='recording',ended_at=NULL")
    db.close()
    result = CliRunner().invoke(app, ["recover", folder.name])
    assert result.exit_code == 0 and "interrupted" in result.stdout
    assert CliRunner().invoke(app, ["recover", "../bad"]).exit_code == 2


def test_flight_clock_and_payload(folder):
    from pyforix.models import Observation

    cfg = RecordingConfig(flight_events=1000, flight_seconds=1, flight_bytes=1500)
    recorder = Recorder(folder, cfg, "script")
    for seq in range(1, 25):
        elapsed = (seq // 10) * 2_000_000_000
        assert recorder.enqueue(Observation(seq, elapsed, CALL if seq == 1 else LINE))
        recorder.writer.accepted = seq
    recorder.finish("completed", 0)
    with reader(folder) as db:
        head = db.execute("SELECT discarded_events+1 FROM sessions").fetchone()[0]
        assert 20 <= head <= 24
        size = sum(
            db.execute("SELECT coalesce(sum(length(" + field + ")),0) FROM " + table).fetchone()[0]
            for table, field in (("checkpoints", "state_blob"), ("state_deltas", "delta_blob"))
        )
        assert 0 < size <= 1500
        for seq in range(head, 25):
            assert state_at(db, seq)["f1"]["locals"]["x"] == {"type": "null"}


def test_flight_budget_too_small(folder):
    rec = Recorder(folder, RecordingConfig(flight_events=10, flight_bytes=5), "script")
    rec.observe(CALL)
    rec.finish("completed", 0)
    assert rec.reason == "flight_window_limit"
    with reader(folder) as db:
        assert db.execute("SELECT count(*) FROM events").fetchone()[0] == 0
