"""Internal storage validation API. Reads only from a trusted, stable snapshot."""

import json
import sqlite3
from typing import Any

from pyforix.recording.deltas import State, apply


class StateUnavailable(ValueError):
    """The requested sequence has no trustworthy reconstruction."""


def decode(row: sqlite3.Row, *, delta: bool = False) -> dict[str, Any]:
    if row["codec"] != "json" or row["model_version"] not in ((1, 2) if delta else (1,)):
        raise StateUnavailable("unsupported representation")
    result = json.loads(row["payload"])
    if type(result) is not dict:
        raise StateUnavailable("invalid record")
    if delta and ("patch" in result) != (row["model_version"] == 2):
        raise StateUnavailable("mismatched delta version")
    return result


def state_at(db: sqlite3.Connection, seq: int) -> State:
    row = db.execute(
        """SELECT seq,codec,model_version,state_blob AS payload FROM checkpoints
        WHERE complete=1 AND seq<=? ORDER BY seq DESC LIMIT 1""",
        (seq,),
    ).fetchone()
    if row is None:
        raise StateUnavailable("no baseline")
    try:
        state = decode(row)
        cursor = row["seq"]
        for delta in db.execute(
            """SELECT seq,codec,model_version,delta_blob AS payload,valid
            FROM state_deltas WHERE seq>? AND seq<=? ORDER BY seq""",
            (cursor, seq),
        ):
            if not delta["valid"] or delta["seq"] != cursor + 1:
                raise StateUnavailable("recording gap")
            apply(state, decode(delta, delta=True))
            cursor += 1
        if cursor != seq:
            raise StateUnavailable("not an available observation")
        return state
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise StateUnavailable("invalid observation chain") from exc
