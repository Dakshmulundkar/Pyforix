from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
from typing import Any

from pyforix.recording.serializer import encode
from pyforix.storage.database import reader
from pyforix.storage.repository import StateUnavailable, state_at


class Replay:
    def __init__(self, folder: Path):
        self.folder = folder
        self.cache: OrderedDict[int, tuple[dict[str, Any], int]] = OrderedDict()
        self.size = 0

    def at(self, seq: int) -> dict[str, Any]:
        if seq in self.cache:
            self.cache.move_to_end(seq)
            return deepcopy(self.cache[seq][0])
        with reader(self.folder) as db:
            stable = db.execute("SELECT status FROM sessions").fetchone()[0] != "recording"
            frames = state_at(db, seq)
            event = dict(db.execute("SELECT * FROM events WHERE seq=?", (seq,)).fetchone())
        fid = event["frame_id"]
        stack: list[str] = []
        while fid:
            if fid in stack or fid not in frames:
                raise StateUnavailable("invalid stack")
            stack.append(fid)
            fid = frames[fid]["parent"]
        result = {**event, "frames": frames, "stack": stack[::-1]}
        size = len(encode(result))
        if stable and size <= 2**20:
            self.size += size
            self.cache[seq] = (deepcopy(result), size)
            while len(self.cache) > 32 or self.size > 4 * 2**20:
                self.size -= self.cache.popitem(last=False)[1][1]
        return result

    def move(self, seq: int, action: str) -> int | None:
        if action not in {
            "back",
            "next",
            "over",
            "exception",
            "frame-back",
            "frame-next",
            "line-back",
            "line-next",
            "thread-back",
            "thread-next",
        }:
            raise ValueError("unknown action")
        reverse = action.endswith("back")
        with reader(self.folder) as db:
            current = db.execute("SELECT * FROM events WHERE seq=?", (seq,)).fetchone()
            if current is None:
                raise StateUnavailable("unknown position")
            filters = ["seq<?" if reverse else "seq>?", "event_type!='SESSION_END'"]
            values = [seq]
            if action == "exception":
                filters.append("event_type='EXCEPTION'")
            elif action == "over" or action.startswith("frame"):
                filters.append("frame_id=?")
                values.append(current["frame_id"])
            elif action.startswith("thread"):
                filters.append("thread_id=?")
                values.append(current["thread_id"])
            elif action.startswith("line"):
                filters.append("event_type='LINE'")
            sql = (
                "SELECT seq FROM events WHERE "
                + " AND ".join(filters)
                + " ORDER BY seq "
                + ("DESC" if reverse else "ASC")
                + " LIMIT 1"
            )
            row = db.execute(sql, values).fetchone()
            return int(row[0]) if row else None

    def history(
        self, frame: str, name: str, after: int = 0, limit: int = 100
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("invalid limit")
        with reader(self.folder) as db:
            rows = db.execute(
                """SELECT * FROM variable_changes WHERE frame_id=? AND variable_name=?
                AND seq>? ORDER BY seq LIMIT ?""",
                (frame, name, after, limit),
            )
            return [dict(r) for r in rows]
