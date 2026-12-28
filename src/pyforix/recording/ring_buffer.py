"""Rotate whole durable segments. No retained delta may precede its baseline."""

import sqlite3
from collections import deque
from dataclasses import dataclass

from pyforix.config import RecordingConfig
from pyforix.models import Observation


class WindowFull(Exception):
    """Even the newest standalone checkpoint cannot fit."""


@dataclass
class Segment:
    seq: int
    elapsed_ns: int
    size: int = 0


class Window:
    """Track actual encoded checkpoint and delta bytes, excluding SQLite overhead."""

    def __init__(self, cfg: RecordingConfig):
        self.cfg = cfg
        self.segments: deque[Segment] = deque()
        self.total = 0

    def reserve(self, item: Observation, size: int, checkpoint: bool) -> bool:
        cfg = self.cfg
        while self.segments:
            first = self.segments[0]
            if (
                item.seq - first.seq < cfg.flight_events
                and (
                    not cfg.flight_seconds
                    or item.elapsed_ns - first.elapsed_ns <= cfg.flight_seconds * 10**9
                )
                and (not cfg.flight_bytes or self.total + size <= cfg.flight_bytes)
            ):
                break
            self.total -= self.segments.popleft().size
        if not self.segments and not checkpoint:
            return False
        if cfg.flight_bytes and size > cfg.flight_bytes:
            raise WindowFull
        if checkpoint:
            self.segments.append(Segment(item.seq, item.elapsed_ns))
        self.segments[-1].size += size
        self.total += size
        return True

    def trim(self, db: sqlite3.Connection) -> None:
        trim(db, self.segments[0].seq)


def trim(db: sqlite3.Connection, head: int) -> None:
    if db.execute("SELECT min(seq) FROM events").fetchone()[0] >= head:
        return
    for table in (
        "variable_changes",
        "state_deltas",
        "exceptions",
        "memory_samples",
        "checkpoints",
        "events",
    ):
        db.execute("DELETE FROM " + table + " WHERE seq<?", (head,))
    db.execute("DELETE FROM frames WHERE exited_seq<?", (head,))
    db.execute("DELETE FROM sources WHERE id NOT IN (SELECT source_id FROM frames)")
    db.execute("UPDATE sessions SET discarded_events=?", (head - 1,))
