"""One SQLite connection owned by a single writer thread."""

import hashlib
import platform
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic
from typing import Any

from pyforix import __version__
from pyforix.analysis.profiling import Site, Summary
from pyforix.config import RecordingConfig
from pyforix.integrations.metadata import labels
from pyforix.models import Observation
from pyforix.recording.checkpoints import History
from pyforix.recording.ring_buffer import Window, WindowFull
from pyforix.recording.serializer import encode
from pyforix.security.redaction import sensitive
from pyforix.storage.database import MIN_BYTES, lease, manifest, utc, writable


class Writer:
    def __init__(self, folder: Path, cfg: RecordingConfig, target: str):
        self.profile: tuple[Summary, list[Site]] | None = None
        self.findings: list[tuple[int | None, str, str]] = []
        self.reports: tuple[tuple[Any, ...], ...] = ()
        self.folder = folder
        self.cfg = cfg
        self.target = target
        self.labels = labels()
        self.history = History(
            min(cfg.checkpoint_interval, max(1, cfg.flight_events // 2))
            if cfg.flight_events
            else cfg.checkpoint_interval,
            Window(cfg) if cfg.flight_events else None,
        )
        self.pending: Queue[Observation | None] = Queue(cfg.queue_capacity)
        self.ready = Event()
        self.finished = Event()
        self.thread = Thread(target=self.run, name="pyforix-writer", daemon=True)
        self.reason: str | None = None
        self.failure: str | None = None
        self.outcome = "interrupted"
        self.exit_code: int | None = None
        self.elapsed = 0
        self.accepted = 0
        self.committed = 0
        self.peak = 0
        self.pressure = 0

    def initialize(self, db: sqlite3.Connection) -> None:
        # Reserve room for the WAL, shared memory, manifest and final metadata.
        pages = (self.cfg.max_session_bytes - 131072) // (3 * 4096)
        db.execute(f"PRAGMA max_page_count={pages:d}")
        config: dict[str, Any] = {
            k: v for k, v in asdict(self.cfg).items() if type(v) in (int, bool)
        }
        config["runtime"] = [
            sys.implementation.name,
            sys.platform,
            sys.byteorder,
            sys.flags.optimize,
            sys.flags.hash_randomization,
        ]
        # User-configured capture policy only. Do not fingerprint live environment values.
        filters = [self.cfg.include_paths, self.cfg.exclude_paths, self.cfg.functions]
        config["scope_digest"] = (
            None
            if any(sensitive(v, self.cfg.exclude_variables) for group in filters for v in group)
            else hashlib.sha256(encode(filters)).hexdigest()
        )
        config["custom_redaction"] = bool(self.cfg.exclude_variables)
        with db:
            db.execute(
                """INSERT INTO sessions(singleton,id,created_at,status,target_display,
                python_version,recorder_version,mode,config_json)
                VALUES(1,?,?,'recording',?,?,?,?,?)""",
                (
                    self.folder.name,
                    utc(),
                    self.target,
                    platform.python_version(),
                    __version__,
                    self.cfg.mode,
                    encode(config).decode(),
                ),
            )
            if self.labels:
                db.execute("CREATE TABLE build_context(name TEXT PRIMARY KEY, value TEXT NOT NULL)")
                db.executemany("INSERT INTO build_context VALUES(?,?)", self.labels.items())
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        manifest(self.folder, "recording", 0, None)

    def commit(self, db: sqlite3.Connection, batch: list[Observation]) -> None:
        with db:
            for item in batch:
                self.history.append(db, item)
            if self.history.window:
                self.history.window.trim(db)
            db.execute(
                """UPDATE sessions SET last_committed_seq=?,queue_peak=?,backpressure_count=?,
                partial_count=partial_count+?,gap_count=gap_count+?,truncated_count=truncated_count+?""",
                (
                    batch[-1].seq,
                    self.peak,
                    self.pressure,
                    sum(i.event.capture_status != "complete" for i in batch),
                    sum(i.event.capture_status == "capture_error" for i in batch),
                    sum(i.event.truncated for i in batch),
                ),
            )
        self.committed = batch[-1].seq
        # Do not let pinned WAL readers cause unbounded sidecar growth.
        if (
            db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()[1] * 4120
            > self.cfg.max_session_bytes // 4
        ) and db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            self.failure = "wal_pressure"

    def drain(self, db: sqlite3.Connection) -> None:
        while not self.failure:
            first = self.pending.get()
            if first is None:
                return
            batch = [first]
            deadline = monotonic() + 0.05
            size = len(first.event.locals_json)
            end = False
            while len(batch) < 256 and size < 1024 * 1024:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                try:
                    item = self.pending.get(timeout=remaining)
                except Empty:
                    break
                if item is None:
                    end = True
                    break
                batch.append(item)
                size += len(item.event.locals_json) + len(item.event.source_text or "")
            self.commit(db, batch)
            if end:
                return

    def finalize(self, db: sqlite3.Connection) -> None:
        reason = self.failure or self.reason
        status = self.outcome
        if reason:
            status = "limited" if reason.endswith("_limit") else "interrupted"
        seq = self.committed
        discarded = db.execute("SELECT discarded_events FROM sessions").fetchone()[0]
        with db:
            db.executemany(
                "INSERT INTO findings(seq,kind,name,result) VALUES(?,'invariant',?,?)",
                (
                    (seq if seq and discarded < seq <= self.committed else None, name, status)
                    for seq, name, status in self.findings
                ),
            )
            db.executemany("INSERT INTO tests VALUES(?,?,?,?,?,?,?,?)", self.reports)
            if self.profile and not self.failure:
                summary, sites = self.profile
                db.execute("INSERT INTO memory_summary VALUES(1,?,?,?,?)", summary)
                db.executemany(
                    "INSERT INTO allocation_sites VALUES(?,?,?,?) ON CONFLICT(relative_path,line) DO UPDATE SET net_bytes=net_bytes+excluded.net_bytes,net_blocks=net_blocks+excluded.net_blocks",
                    sites,
                )
            if not self.failure:
                seq += 1
                db.execute(
                    """INSERT INTO events(seq,elapsed_ns,event_type,phase,thread_id,capture_status)
                    VALUES(?,?,'SESSION_END','marker','t1',?)""",
                    (seq, self.elapsed, "incomplete" if reason else "finished"),
                )
            db.execute(
                """UPDATE sessions SET ended_at=?,status=?,exit_code=?,outcome=?,reason=?,
                last_committed_seq=?,dropped_events=?,queue_peak=?,backpressure_count=?""",
                (
                    utc(),
                    status,
                    self.exit_code,
                    self.outcome,
                    reason,
                    seq,
                    self.accepted - self.committed,
                    self.peak,
                    self.pressure,
                ),
            )
        manifest(self.folder, status, seq, reason)

    def run(self) -> None:
        try:
            with lease(self.folder):
                if self.cfg.max_session_bytes < MIN_BYTES:
                    self.failure = "session_bytes_limit"
                    manifest(self.folder, "limited", 0, self.failure)
                    return
                with writable(self.folder, create=True) as db:
                    self.initialize(db)
                    self.ready.set()
                    try:
                        self.drain(db)
                    except sqlite3.Error as exc:
                        self.failure = (
                            "session_bytes_limit"
                            if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
                            else "write_error"
                        )
                    except WindowFull:
                        self.failure = "flight_window_limit"
                    except OverflowError:
                        self.failure = "active_state_limit"
                    except Exception:  # noqa: BLE001 - fail closed without target details
                        self.failure = "writer_error"
                    if self.failure:
                        self.finished.wait()
                    self.finalize(db)
        except Exception:  # noqa: BLE001 - no target information in diagnostics
            self.failure = "storage_error"
        finally:
            self.ready.set()
