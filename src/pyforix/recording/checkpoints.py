"""Persist event dependencies within the writer's transaction."""

import hashlib
import sqlite3

from pyforix.models import Observation
from pyforix.recording.deltas import Timeline
from pyforix.recording.ring_buffer import Window, WindowFull
from pyforix.recording.serializer import encode


class History:
    def __init__(self, interval: int, window: Window | None = None):
        self.window = window
        self.timeline = Timeline()
        self.interval = interval
        self.baseline_required = True
        self.sources: dict[str, int] = {}

    def append(self, db: sqlite3.Connection, item: Observation) -> None:
        seq, e = item.seq, item.event
        fid = e.frame_id
        if e.event_type == "CALL":
            # Only explicitly permitted, already sanitized text reaches the writer.
            digest = (
                hashlib.sha256(e.source_text.encode()).hexdigest()
                if e.source_text is not None
                else e.source_status
            )
            source = db.execute(
                """INSERT INTO sources(relative_path,content_hash,content_text,capture_status)
                VALUES (?,?,?,?) ON CONFLICT(relative_path,content_hash) DO NOTHING""",
                (e.source, digest, e.source_text, e.source_status),
            )
            sid = (
                source.lastrowid
                if source.rowcount
                else db.execute(
                    "SELECT id FROM sources WHERE relative_path=? AND content_hash=?",
                    (e.source, digest),
                ).fetchone()[0]
            )
            if sid is None:
                raise ValueError("missing source")
            self.sources[fid] = sid
            db.execute(
                "INSERT INTO frames VALUES(?,?,?,?,?,?,?,NULL,?)",
                (
                    fid,
                    e.parent_frame_id,
                    sid,
                    e.function,
                    e.first_line,
                    e.thread_id,
                    seq,
                    e.task_id,
                ),
            )
        sid = self.sources[fid]
        if e.event_type == "RETURN":
            db.execute("UPDATE frames SET exited_seq=? WHERE id=?", (seq, fid))
            del self.sources[fid]
        gap = e.capture_status == "capture_error"
        db.execute(
            "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                seq,
                item.elapsed_ns,
                "GAP" if gap else e.event_type,
                "marker" if gap else e.phase,
                e.thread_id,
                fid,
                sid,
                e.line,
                e.previous_observed_line,
                e.capture_status,
            ),
        )
        if item.memory:
            db.execute("INSERT INTO memory_samples VALUES(?,?,?,?)", (seq, *item.memory))
        if e.exception_type:
            db.execute(
                "INSERT INTO exceptions VALUES(?,?,?,'observed')",
                (seq, e.exception_type, encode(e.traceback).decode()),
            )
        delta, changes = self.timeline.advance(e, sid)
        db.executemany(
            "INSERT INTO variable_changes VALUES(?,?,?,?,?,?,?)",
            ((seq, fid, *change) for change in changes),
        )
        checkpoint = not gap and (self.baseline_required or seq % self.interval == 0)
        blob = encode(self.timeline.frames if checkpoint else delta)
        if self.window and not self.window.reserve(item, len(blob), checkpoint):
            if gap:
                raise WindowFull
            checkpoint = True
            blob = encode(self.timeline.frames)
            self.window.reserve(item, len(blob), True)
        if checkpoint:
            db.execute(
                "INSERT INTO checkpoints VALUES(?,'json',1,?,1)",
                (seq, blob),
            )
        else:
            db.execute(
                "INSERT INTO state_deltas VALUES(?,'json',2,?,?)",
                (seq, blob, int(not gap)),
            )
        self.baseline_required = gap
