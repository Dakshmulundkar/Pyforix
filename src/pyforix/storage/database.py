"""Connections for trusted local session files only."""

import json
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from pyforix.recording.serializer import encode

DATABASE = "recording.sqlite3"
MIN_BYTES = 512 * 1024


def utc() -> str:
    return datetime.now(UTC).isoformat()


def validate(db: sqlite3.Connection) -> None:
    if db.execute("SELECT version FROM schema_meta ORDER BY version").fetchall() not in (
        [(1,)],
        [(1,), (2,)],
        [(1,), (2,), (3,)],
        [(1,), (2,), (3,), (4,)],
    ):
        raise ValueError("unsupported recording schema")


def migrate(db: sqlite3.Connection) -> None:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        sql = (Path(__file__).parent / "migrations" / "001.sql").read_text(encoding="utf-8-sig")
        db.executescript(sql)
    validate(db)
    if db.execute("SELECT max(version) FROM schema_meta").fetchone()[0] == 1:
        db.executescript(
            (Path(__file__).parent / "migrations" / "002.sql").read_text(encoding="utf-8-sig")
        )

    if db.execute("SELECT max(version) FROM schema_meta").fetchone()[0] == 2:
        db.executescript(
            (Path(__file__).parent / "migrations" / "003.sql").read_text(encoding="utf-8-sig")
        )

    if db.execute("SELECT max(version) FROM schema_meta").fetchone()[0] == 3:
        db.executescript(
            (Path(__file__).parent / "migrations" / "004.sql").read_text(encoding="utf-8-sig")
        )


def check_folder(folder: Path) -> None:
    if str(UUID(folder.name)) != folder.name or folder.resolve() != folder.absolute():
        raise ValueError("invalid session directory")
    for name in (
        DATABASE,
        DATABASE + "-wal",
        DATABASE + "-shm",
        "writer.lock",
        "manifest.json",
        "manifest.tmp",
        "preferences.json",
        "preferences.tmp",
    ):
        if (folder / name).is_symlink():
            raise ValueError("redirected session file")


@contextmanager
def lease(folder: Path) -> Iterator[None]:
    """Auto-released by the OS even on hard process termination."""
    check_folder(folder)
    with (folder / "writer.lock").open("a+b") as lock:
        lock.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def manifest(folder: Path, status: str, seq: int, reason: str | None) -> None:
    temp = folder / "manifest.tmp"
    with temp.open("wb") as f:
        f.write(
            encode(
                {
                    "schema_version": 1,
                    "session_id": folder.name,
                    "status": status,
                    "last_committed_seq": seq,
                    "reason": reason,
                }
            )
        )
        f.flush()
        os.fsync(f.fileno())
    temp.replace(folder / "manifest.json")


@contextmanager
def writable(folder: Path, *, create: bool) -> Iterator[sqlite3.Connection]:
    path = folder / DATABASE
    if create:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        if create:
            db.execute("PRAGMA page_size=4096")
        else:
            validate(db)
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise ValueError("WAL unavailable")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA cache_spill=OFF")
        db.execute("PRAGMA journal_size_limit=0")
        if create:
            migrate(db)
        yield db
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


@contextmanager
def reader(folder: Path) -> Iterator[sqlite3.Connection]:
    check_folder(folder)
    with closing(sqlite3.connect((folder / DATABASE).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        validate(db)
        if db.execute("SELECT id FROM sessions").fetchone() != (folder.name,):
            raise ValueError("session mismatch")
        db.row_factory = sqlite3.Row
        yield db


def recover(folder: Path, exit_code: int | None = None) -> dict[str, Any]:
    """Acquire writer lease before examining a possibly orphaned WAL."""
    with lease(folder), writable(folder, create=False) as db:
        if db.execute("SELECT id FROM sessions").fetchone() != (folder.name,):
            raise ValueError("session mismatch")
        if (
            db.execute("PRAGMA quick_check").fetchone() != ("ok",)
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("damaged database")
        discarded = (
            db.execute("SELECT discarded_events FROM sessions").fetchone()[0]
            if db.execute("SELECT max(version) FROM schema_meta").fetchone()[0] >= 3
            else 0
        )
        last = db.execute("SELECT last_committed_seq FROM sessions").fetchone()[0]
        if db.execute("SELECT count(*),coalesce(max(seq),0) FROM events").fetchone() != (
            last - discarded,
            last,
        ):
            raise ValueError("invalid committed prefix")
        with db:
            db.execute(
                """UPDATE sessions SET status='interrupted',reason='unclean_exit',
                ended_at=?,exit_code=? WHERE status='recording'""",
                (utc(), exit_code),
            )
        status, seq, reason = db.execute(
            "SELECT status,last_committed_seq,reason FROM sessions"
        ).fetchone()
        manifest(folder, status, seq, reason)
    result: dict[str, Any] = json.loads((folder / "manifest.json").read_bytes())
    return result
