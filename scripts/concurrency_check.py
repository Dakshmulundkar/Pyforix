"""Stress the installed recorder with concurrent account updates in a private test folder."""

import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import perf_counter

from pyforix import Recorder
from pyforix.storage.catalog import folder_for
from pyforix.storage.database import reader
from pyforix.storage.repository import state_at

WORKERS = 4
COUNT = 2500


def update(account, barrier):
    credentials = {"api-key": "LOCAL_TEST_CANARY"}
    balance = account
    barrier.wait(timeout=30)
    for _ in range(COUNT):
        balance += 1
    return balance if credentials else None


def check():
    barrier = Barrier(WORKERS)
    start = perf_counter()
    with (
        Recorder(
            root=Path(__file__).parent,
            functions=["update"],
            threads=True,
            queue_capacity=16,
            capture_source=True,
        ) as rec,
        ThreadPoolExecutor(max_workers=WORKERS) as pool,
    ):
        jobs = [pool.submit(update, i, barrier) for i in range(WORKERS)]
        assert [job.result() for job in jobs] == [COUNT + i for i in range(WORKERS)]
    elapsed = perf_counter() - start
    folder = folder_for(rec.session_id)
    with reader(folder) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        assert db.execute("SELECT dropped_events FROM sessions").fetchone()[0] == 0
        frames = db.execute("SELECT id,thread_id,exited_seq FROM frames").fetchall()
        assert len(frames) == len({row[1] for row in frames}) == WORKERS
        accounts = set()
        for fid, lane, end in frames:
            local = state_at(db, end)[fid]["locals"]
            account = local["account"]["value"]
            accounts.add(account)
            assert local["balance"]["value"] == account + COUNT
            rows = db.execute(
                "SELECT scalar_number FROM variable_changes WHERE frame_id=? "
                "AND variable_name='balance' ORDER BY seq",
                (fid,),
            )
            assert [row[0] for row in rows] == list(range(account, account + COUNT + 1))
            assert not db.execute(
                "SELECT 1 FROM events WHERE frame_id=? AND thread_id!=?", (fid, lane)
            ).fetchone()
        assert accounts == set(range(WORKERS))
        events = db.execute("SELECT count(*) FROM events").fetchone()[0]
    for file in folder.iterdir():
        if file.is_file():
            assert b"LOCAL_TEST_CANARY" not in file.read_bytes()
    print(f"{WORKERS} threads, {events} events, {elapsed:.2f} seconds, all balances verified")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["PYFORIX_HOME"] = tmp
        check()
