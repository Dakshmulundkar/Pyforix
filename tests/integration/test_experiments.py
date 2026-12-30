import asyncio
import os
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from pyforix import Recorder
from pyforix.analysis.flaky import experiment
from pyforix.storage.catalog import folder_for
from pyforix.storage.database import reader
from pyforix.storage.repository import state_at


def worker():
    for i in range(50):
        x = i
    return x


async def task():
    await asyncio.sleep(0)
    return worker()


async def gather():
    return await asyncio.gather(task(), task())


def test_lanes(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent, threads=True, tasks=True) as rec:
        thread = threading.Thread(target=worker)
        thread.start()
        assert asyncio.run(gather()) == [49, 49]
        thread.join()
    assert threading.gettrace() is None
    with reader(folder_for(rec.session_id)) as db:
        assert db.execute("SELECT count(distinct thread_id) FROM frames").fetchone()[0] == 2
        assert (
            db.execute(
                "SELECT count(distinct task_id) FROM frames WHERE function_name='task'"
            ).fetchone()[0]
            == 2
        )


def test_worker_outlives_recording(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    ready = threading.Event()
    resume = threading.Event()
    hooks = []

    def background():
        ready.set()
        resume.wait(20)
        worker()
        hooks.append(sys.gettrace())

    thread = threading.Thread(target=background, daemon=True)
    try:
        with Recorder(root=Path(__file__).parent, threads=True):
            thread.start()
            assert ready.wait(10)
    finally:
        resume.set()
        thread.join(10)
    assert hooks == [None]


def test_global_observed_in_overlapping_threads(monkeypatch, tmp_path):
    from pyforix.analysis.profiling import metrics

    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    monkeypatch.setitem(globals(), "shared_balance", 100)
    barrier = threading.Barrier(2)

    def update():
        global shared_balance
        barrier.wait(10)
        shared_balance -= 10
        barrier.wait(10)
        return shared_balance

    with Recorder(
        root=Path(__file__).parent,
        threads=True,
        capture_globals=True,
        functions=["update"],
        max_collection_items=100,
    ) as rec:
        workers = [threading.Thread(target=update) for _ in range(2)]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join(15)
    hits = metrics(folder_for(rec.session_id))["shared_observations"]
    assert any(
        h["name"] == "global:shared_balance"
        and h["before"] < h["after"]
        and h["first_lane"] != h["second_lane"]
        for h in hits
    )


def test_flight(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent, flight_events=30, checkpoint_interval=10) as rec:
        for _ in range(6):
            worker()
    with reader(folder_for(rec.session_id)) as db:
        discarded = db.execute("SELECT discarded_events FROM sessions").fetchone()[0]
        rows = db.execute(
            "SELECT seq,frame_id FROM events WHERE frame_id IS NOT NULL ORDER BY seq"
        ).fetchall()
        assert discarded > 500 and rows[0][0] == discarded + 1
        assert 20 <= len(rows) <= 30
        for seq, fid in rows:
            assert fid in state_at(db, seq)


def test_experiment(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path / "results"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "test_order.py").write_text(
        "import os,time\ndef test_run(): assert os.environ['PYTHONHASHSEED']=='1'\ndef test_slow(): time.sleep(10)"
    )
    data = experiment("test_order.py::test_run", 2, 30)
    assert [a["outcome"] for a in data["attempts"]] == ["passed", "failed"]
    import json

    with reader(folder_for(data["attempts"][0]["session"])) as db:
        payload = json.loads(db.execute("SELECT summary FROM experiment").fetchone()[0])
        assert payload["attempts"] == data["attempts"]
        assert "comparison" not in payload
    assert data["comparison"]
    assert data["counts"]["passed"] == data["counts"]["failed"] == 1
    assert data["clusters"][0]["failed_attempts"] == [2]
    assert experiment("test_order.py::test_slow", 1, 1)["attempts"][0]["outcome"] == "timeout"


def test_experiment_accepts_noncanonical_temp_root(monkeypatch, tmp_path):
    # Model Windows short paths even on volumes with 8.3 aliases disabled.
    @contextmanager
    def aliased_temp():
        with original() as directory:
            child = Path(directory) / "child"
            child.mkdir()
            yield str(child / "..")

    original = tempfile.TemporaryDirectory
    monkeypatch.setattr(tempfile, "TemporaryDirectory", aliased_temp)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path / "data"))
    # With a venv launcher in between, pytest could survive the launcher's timeout.
    (tmp_path / "test_sample.py").write_text(
        "import os, sys\n"
        "def test_ok():\n"
        f"    assert os.getppid() == {os.getpid()}\n"
        f"    assert sys.prefix == {sys.prefix!r}\n",
        encoding="utf-8",
    )
    attempt = experiment("test_sample.py::test_ok", runs=1)["attempts"][0]
    assert attempt["outcome"] == "passed"
    with reader(folder_for(attempt["session"])) as db:
        assert db.execute("SELECT status FROM sessions").fetchone()[0] == "completed"


def test_trigger(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent, flight_events=30) as rec:
        worker()
        rec.trigger()
        worker()
    folder = folder_for(rec.session_id)
    with reader(folder) as db:
        row = db.execute("SELECT * FROM sessions").fetchone()
        assert row["reason"] == "trigger_limit" and row["last_committed_seq"] < 150
        assert row["discarded_events"] > 0
    from pyforix.storage.database import recover

    assert recover(folder)["status"] == "limited"
