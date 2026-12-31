"""Alternate two installed CLIs and compare recorded evidence on synthetic fixtures."""

import argparse
import hashlib
import json
import os
import sqlite3
import statistics
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path

from workloads import CASES

from pyforix.recording.deltas import apply


def measure(python: Path, fixture: str):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "case.py").write_text(CASES[fixture], encoding="utf8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYFORIX_")}
        start = time.perf_counter()
        subprocess.run(
            [python, "-I", "-m", "pyforix", "record", "case.py"],
            check=True,
            cwd=root,
            env={**env, "PYFORIX_HOME": str(root)},
            capture_output=True,
            timeout=90,
        )
        elapsed = time.perf_counter() - start
        path = next(root.glob("sessions/*/recording.sqlite3"))
        with closing(sqlite3.connect(path)) as db:
            version, status, dropped, gaps = db.execute(
                "SELECT recorder_version,status,dropped_events,gap_count FROM sessions"
            ).fetchone()
            if status != "completed" or gaps or dropped:
                raise ValueError("Incomplete recording")
            digest = hashlib.sha256()
            for query in (
                "SELECT seq,event_type,frame_id,line,capture_status FROM events ORDER BY seq",
                "SELECT state_blob FROM checkpoints ORDER BY seq",
            ):
                for row in db.execute(query):
                    digest.update(repr(row).encode())
            state = {}
            for checkpoint, delta in db.execute("""SELECT c.state_blob,d.delta_blob FROM events e
                LEFT JOIN checkpoints c USING(seq) LEFT JOIN state_deltas d USING(seq)
                WHERE e.frame_id IS NOT NULL ORDER BY e.seq"""):
                if checkpoint:
                    state = json.loads(checkpoint)
                else:
                    apply(state, json.loads(delta))
                digest.update(json.dumps(state, sort_keys=True).encode())
        return version, elapsed, digest.digest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("python", nargs=2, type=Path)
    args = parser.parse_args()
    interpreters = [path.resolve(strict=True) for path in args.python]
    for case in ("recursion", "loop"):
        reference = None
        samples = {}
        for i in range(6):
            for exe in interpreters[:: 1 if i % 2 else -1]:
                label, seconds, evidence = measure(exe, case)
                if reference is not None and reference != evidence:
                    raise ValueError(f"Recorded evidence differs for {case}")
                reference = evidence
                if i:
                    samples.setdefault(label, []).append(seconds)
        if len(samples) != 2:
            raise ValueError("Choose distinct installed versions")
        for label, times in sorted(samples.items()):
            print(
                json.dumps(
                    {
                        "case": case,
                        "version": label,
                        "median": statistics.median(times),
                        "p95": max(times),
                        "seconds": times,
                    }
                ),
                flush=True,
            )
