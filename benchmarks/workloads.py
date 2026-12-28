"""Measure local end-to-end cost. Never accepts a user recording."""

import argparse
import json
import math
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import psutil

from pyforix.recording.deltas import apply
from pyforix.recording.serializer import encode
from pyforix.storage.database import reader

CASES = {
    "loop": "x=0\nfor i in range(1200):\n    x+=i\nassert x==719400\n",
    "recursion": "def sum_to(n):\n    return n+sum_to(n-1) if n else 0\nfor i in range(8):\n    assert sum_to(24)==300\n",
    "mutation": "a=list(range(24))\nb=a\nfor i in range(160):\n    a[i%24]=i\nassert b[15]==159\n",
    "request": "def handle(order):\n    total=order['price']*order['quantity']\n    return {'amount':total}\nfor i in range(120):\n    assert handle({'price':i,'quantity':3})['amount']==3*i\n",
    "pytest": "def test_balance():\n    balance=100\n    for i in range(50):\n        balance-=1\n    assert balance==50\n",
}


def sizes(folder: Path):
    # Clone only this throwaway fixture. Leave the source database untouched.
    with reader(folder) as db, closing(sqlite3.connect(":memory:")) as clone:
        db.backup(clone)

        def size():
            clone.execute("VACUUM")
            return (
                clone.execute("PRAGMA page_count").fetchone()[0]
                * clone.execute("PRAGMA page_size").fetchone()[0]
            )

        compact = size()
        state = {}
        with clone:
            clone.execute("DELETE FROM state_deltas")
            clone.execute("DELETE FROM checkpoints")
            for seq, full, delta in db.execute("""SELECT seq,state_blob,delta_blob FROM events
                LEFT JOIN checkpoints USING(seq) LEFT JOIN state_deltas USING(seq)
                WHERE frame_id IS NOT NULL ORDER BY seq"""):
                if full:
                    state = json.loads(full)
                else:
                    apply(state, json.loads(delta))
                clone.execute(
                    "INSERT INTO checkpoints VALUES(?,'json',1,?,1)", (seq, encode(state))
                )
        return compact, size()


def run(case, mode, measure):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        script = "test_case.py"
        (root / script).write_text(CASES[case])
        cmd = [sys.executable]
        if case == "pytest":
            cmd += ["-m", "pytest", "-q", script]
            if mode:
                cmd += [
                    "-p",
                    "pyforix.integrations.pytest_plugin",
                    "--pyforix",
                    "--pyforix-mode",
                    mode,
                ]
        elif mode:
            cmd += ["-m", "pyforix", "record", script, "--mode", mode]
        else:
            cmd += [script]
        env = {**os.environ, "PYFORIX_HOME": temp, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
        peak = 0
        start = time.perf_counter()
        with subprocess.Popen(
            cmd, cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as proc:
            parent = psutil.Process(proc.pid)
            while proc.poll() is None:
                try:
                    peak = max(peak, sum(p.memory_info().rss for p in [parent, *parent.children()]))
                except psutil.Error:
                    pass
                time.sleep(0.01)
            if proc.returncode:
                raise RuntimeError((case, mode, proc.returncode))
        seconds = time.perf_counter() - start
        result = {"seconds": round(seconds, 5), "sampled_tree_rss": peak}
        if mode:
            folder = next((root / "sessions").iterdir())
            with reader(folder) as db:
                status, count, drops = db.execute(
                    "SELECT status,last_committed_seq,dropped_events FROM sessions"
                ).fetchone()
                assert status == "completed" and count > 1 and drops == 0
                result["events"] = count - 1
            if measure:
                result["db_bytes"], result["full_snapshot_bytes"] = sizes(folder)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if not 3 <= args.runs <= 50:
        parser.error("Use 3 to 50 repetitions")
    rows = []
    for case in CASES:
        for mode in ("", "standard", "lightweight", "deep"):
            run(case, mode, False)
            samples = [run(case, mode, i == 0) for i in range(args.runs)]
            times = sorted(s["seconds"] for s in samples)
            row = {
                "fixture": case,
                "mode": mode or "vanilla",
                "median": statistics.median(times),
                "p95": times[math.ceil(0.95 * len(times)) - 1],
                "samples": samples,
            }
            rows.append(row)
            print(case, mode, row["median"], flush=True)
            args.output.write_text(
                json.dumps(
                    {
                        "python": platform.python_version(),
                        "os": platform.platform(),
                        "cpu": platform.machine(),
                        "logical_cores": os.cpu_count(),
                        "ram_bytes": psutil.virtual_memory().total,
                        "repetitions": args.runs,
                        "rows": rows,
                    },
                    indent=2,
                )
                + "\n"
            )


if __name__ == "__main__":
    main()
