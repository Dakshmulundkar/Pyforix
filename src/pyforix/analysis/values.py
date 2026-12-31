"""Compare observed scalar changes by invocation. Never evaluate target expressions."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from pyforix.storage.database import reader
from pyforix.storage.repository import state_at

type Row = dict[str, Any]


def trail(db: sqlite3.Connection, frame: str, name: str) -> Row:
    meta = db.execute(
        """SELECT f.function_name,f.entered_seq,f.exited_seq,
        s.mode,s.config_json,s.gap_count,s.dropped_events,s.status
        FROM frames f CROSS JOIN sessions s WHERE f.id=?""",
        (frame,),
    ).fetchone()
    if not meta:
        raise ValueError("missing frame")
    changes = db.execute(
        """SELECT v.seq,v.operation,v.value_status,e.previous_observed_line,v.type_tag,v.scalar_number
        FROM variable_changes v JOIN events e USING(seq)
        WHERE v.frame_id=? AND v.variable_name=? ORDER BY v.seq LIMIT 65""",
        (frame, name),
    ).fetchall()
    points = []
    issues = []
    if len(changes) > 64:
        issues.append("Showing the first 64 changes")
    if (
        db.execute("SELECT count(*) FROM frames WHERE function_name=?", (meta[0],)).fetchone()[0]
        != 1
    ):
        issues.append("Repeated invocation. Compare a single call per run")
    if not meta[2] or meta[5] or meta[6] or meta[7] not in ("completed", "failed"):
        issues.append("Incomplete session")
    if not changes:
        issues.append("No matching changes")
    entry = state_at(db, meta[1])[frame]
    inputs = entry["locals"]
    if entry["quality"] != "complete" or any(
        v["type"] not in ("int", "float", "bool", "null") for v in inputs.values()
    ):
        issues.append("Inputs incomplete or non-numeric")
    for seq, op, status, line, tag, number in changes[:64]:
        # Indexed integers are exact within the projection budget.
        if tag == "int" and number is not None:
            value = {"type": tag, "value": int(number)}
        else:
            value = state_at(db, seq)[frame]["locals"].get(name, {})
        known = (
            status == "known"
            and value.get("type") in ("int", "float", "bool", "null")
            and not isinstance(value.get("value"), str)
        )
        if not known:
            issues.append("Binding missing or unavailable")
        points.append(
            {
                "seq": seq,
                "operation": op,
                "line": line,
                "value": json.dumps(value.get("value")) if known else None,
            }
        )
    return {
        "observed_end": len(changes) <= 64
        and bool(meta[2])
        and not (meta[5] or meta[6])
        and meta[7] in ("completed", "failed"),
        "points": points,
        "issues": list(dict.fromkeys(issues)),
        "inputs": inputs,
        "function": meta[0],
        "scope": (meta[3], json.loads(meta[4]).get("scope_digest")),
    }


def explain(
    folder: Path, frame: str, name: str, baseline: Path | None = None, expected: str | None = None
) -> Row:
    with reader(folder) as db:
        current = trail(db, frame, name)
    points = current["points"]
    issues = current["issues"]
    result: Row = {"points": points, "issues": issues, "first": None, "last_match": None}
    if expected is not None and current["observed_end"]:
        value = json.loads(expected)
        if type(value) not in (int, float, bool, type(None)):
            raise ValueError("numeric or boolean expected")
        target = json.dumps(value, allow_nan=False)
        result["matches"] = (
            points[-1]["value"] == target if points and points[-1]["value"] is not None else None
        )
    if baseline:
        with reader(baseline) as db:
            matches = db.execute(
                """SELECT id FROM frames WHERE function_name=? LIMIT 2""", (current["function"],)
            ).fetchall()
            if (
                len(matches) != 1
                or db.execute("SELECT status FROM sessions").fetchone()[0] != "completed"
            ):
                issues.append("Baseline requires one matching invocation in a completed run")
                return result
            other = trail(db, matches[0][0], name)
        issues.extend("Baseline · " + i for i in other["issues"])
        if current["scope"] != other["scope"] or not current["scope"][1]:
            issues.append("Recording scopes differ or are unavailable")
        if json.dumps(current["inputs"], sort_keys=True) != json.dumps(
            other["inputs"], sort_keys=True
        ):
            issues.append("Different recorded inputs")
        if not issues:
            result["baseline"] = other["points"]
            for i, point in enumerate(points):
                if i >= len(other["points"]) or point["value"] != other["points"][i]["value"]:
                    result["first"] = point["seq"]
                    break
                result["last_match"] = point["seq"]
            if len(points) < len(other["points"]) and not result["first"]:
                issues.append("Candidate ends before the next baseline change")
    return result
