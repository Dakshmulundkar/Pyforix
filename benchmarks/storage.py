"""Run the real CLI against a deterministic loop. No saved trace fixtures."""

import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from pyforix.recording.deltas import apply
from pyforix.storage.database import DATABASE, reader
from pyforix.storage.repository import state_at


def run(folder: Path):
    (folder / "counter.py").write_text("value=0\nwhile value<50000:\n    value+=1\n")
    start = time.perf_counter()
    peak_disk = peak_rss = 0
    with subprocess.Popen(
        [sys.executable, "-m", "pyforix", "record", "counter.py"],
        cwd=folder,
        env={**os.environ, "PYFORIX_HOME": str(folder)},
    ) as process:
        parent = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                peak_rss = max(
                    [peak_rss] + [child.memory_info().rss for child in parent.children()]
                )
                peak_disk = max(
                    peak_disk, sum(p.stat().st_size for p in folder.glob("sessions/*/*"))
                )
            except (psutil.Error, FileNotFoundError):
                pass
            time.sleep(0.05)
        assert process.returncode == 0
    duration = time.perf_counter() - start
    path = next(folder.rglob(DATABASE))
    with reader(path.parent) as db:
        session = db.execute("SELECT * FROM sessions").fetchone()
        assert session["status"] == "limited" and session["reason"] == "event_limit"
        assert session["last_committed_seq"] == 100001 and session["dropped_events"] == 0
        assert 0 < session["queue_peak"] <= 512
        assert peak_disk <= 256 * 1024**2
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchone()
        state = {}
        checkpoints = 0
        for n, row in enumerate(
            db.execute("""SELECT e.seq,c.state_blob,d.delta_blob,d.valid
            FROM events e LEFT JOIN checkpoints c USING(seq) LEFT JOIN state_deltas d USING(seq)
            WHERE e.seq<=100000 ORDER BY e.seq"""),
            1,
        ):
            assert n == row["seq"]
            if n == 1 or n % 100 == 0:
                state = json.loads(row["state_blob"])
                checkpoints += 1
            else:
                assert row["valid"]
                apply(state, json.loads(row["delta_blob"]))
            assert list(state) == ["f1"]
            assert state["f1"]["locals"] == (
                {} if n < 3 else {"value": {"type": "int", "value": (n - 3) // 2}}
            )
        assert n == 100000
        latencies = []
        for i in range(200):
            seq = 3 + (i * 997) % 99998
            t = time.perf_counter()
            result = state_at(db, seq)
            latencies.append((time.perf_counter() - t) * 1000)
            assert result["f1"]["locals"]["value"]["value"] == (seq - 3) // 2
        print(
            json.dumps(
                {
                    "python": platform.python_version(),
                    "os": platform.platform(),
                    "observations": n,
                    "checkpoints": checkpoints,
                    "queue_peak": session["queue_peak"],
                    "pressure": session["backpressure_count"],
                    "db_bytes": path.stat().st_size,
                    "sampled_session_bytes": peak_disk,
                    "sampled_child_rss": peak_rss,
                    "record_seconds": round(duration, 3),
                    "lookup_p95_ms": round(statistics.quantiles(latencies, n=100)[94], 3),
                }
            )
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp).resolve())
