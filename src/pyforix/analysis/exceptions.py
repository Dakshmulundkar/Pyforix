"""Evidence uses only frozen data and opt-in, sanitized source text."""

import ast
import sqlite3
from pathlib import Path
from typing import Any

from pyforix.analysis.context import references, statement
from pyforix.analysis.investigate import origins
from pyforix.storage.database import reader
from pyforix.storage.repository import StateUnavailable, state_at

type Value = dict[str, Any]


def operands(kind: str, node: ast.stmt | None, bindings: dict[str, Value]) -> dict[str, str]:
    hits: dict[str, str] = {}
    if node is None:
        # Without an expression, zero/null are weak contextual clues only.
        for name, value in bindings.items():
            if (
                kind == "ZeroDivisionError"
                and value["type"] in ("int", "float")
                and value.get("value") == 0
            ):
                hits[name] = "Observed zero. Divisor unknown."
            elif kind == "AttributeError" and value["type"] == "null":
                hits[name] = "Observed None. Receiver unknown."
        return hits
    if kind in ("AssertionError", "TypeError"):
        if kind == "AssertionError" and not isinstance(node, ast.Assert):
            return hits
        for name in sorted(references(node.test if isinstance(node, ast.Assert) else node)):
            hits[name] = (
                "Read by the recorded assertion"
                if kind == "AssertionError"
                else "Operand in the recorded expression"
            )
    for expr in ast.walk(node):
        if (
            kind == "ZeroDivisionError"
            and isinstance(expr, ast.BinOp)
            and isinstance(expr.op, (ast.Div, ast.FloorDiv, ast.Mod))
            and isinstance(expr.right, ast.Name)
        ):
            name = expr.right.id
            value = bindings.get(name, {})
            if value.get("type") in ("int", "float") and value.get("value") == 0:
                hits[name] = "Observed zero used as a divisor"
        if (
            kind == "AttributeError"
            and isinstance(expr, ast.Attribute)
            and isinstance(expr.value, ast.Name)
        ):
            name = expr.value.id
            if bindings.get(name, {}).get("type") == "null":
                hits[name] = "Attribute receiver was None"
        if not isinstance(expr, ast.Subscript) or not isinstance(expr.value, ast.Name):
            continue
        container = bindings.get(expr.value.id, {})
        if container.get("truncated"):
            continue
        keynode = expr.slice
        if isinstance(keynode, ast.Name):
            key = bindings.get(keynode.id, {})
            if key.get("type") not in ("int", "str"):
                continue
            index = key.get("value")
            name = keynode.id
        elif isinstance(keynode, ast.Constant):
            index = keynode.value
            name = expr.value.id
        else:
            continue
        if (
            kind == "IndexError"
            and container.get("type") in ("list", "tuple")
            and type(index) is int
        ):
            length = len(container["items"])
            if not -length <= index < length:
                hits[name] = "Index outside the recorded sequence length"
        if kind == "KeyError" and container.get("type") == "dict" and type(index) in (str, int):
            keys = [k for k, _ in container["items"]]
            if all(
                k["type"] in ("str", "int", "bool", "null") and k.get("value") != index
                for k in keys
            ):
                hits[name] = "Key absent from the recorded mapping"
    return hits


def repeated_decrease(db: sqlite3.Connection, row: sqlite3.Row) -> list[Value]:
    """Check the latest returned child of an assertion for consecutive equal decreases."""
    child = db.execute(
        """SELECT id FROM frames WHERE parent_id=? AND exited_seq<?
        ORDER BY exited_seq DESC LIMIT 1""",
        (row["frame_id"], row["seq"]),
    ).fetchone()
    if not child:
        return []
    series: dict[str, list[sqlite3.Row]] = {}
    for r in db.execute(
        """SELECT v.variable_name,v.scalar_number,v.seq,e.previous_observed_line,e.source_id
        FROM variable_changes v JOIN events e USING(seq) WHERE v.frame_id=?
        ORDER BY v.seq DESC LIMIT 128""",
        (child[0],),
    ):
        series.setdefault(r[0], []).append(r)
    for name, values in series.items():
        if len(values) < 3:
            continue
        first, second, third = reversed(values[:3])
        a, b, c = first[1], second[1], third[1]
        if (
            None in (a, b, c)
            or not a > b > c
            or a - b != b - c
            or not second[3]
            or not third[3]
            or second[3] == third[3]
        ):
            continue
        if db.execute(
            "SELECT 1 FROM events WHERE seq BETWEEN ? AND ? AND event_type='GAP'",
            (first[2], third[2]),
        ).fetchone():
            continue
        return [
            {
                "name": name,
                "type": "numeric",
                "last_change": third[2],
                "source_match": False,
                "frame_id": child[0],
                "source_id": third[4],
                "observations": [v[2] for v in (first, second, third)],
                "reason": f"Possible duplicate deduction. Equal decreases observed at #{second[2]} and #{third[2]} after lines {second[3]} and {third[3]} in the last returned child.",
            }
        ]
    return []


def explain(db: sqlite3.Connection, row: sqlite3.Row) -> Value:
    seq = row["seq"]
    kind = row["type_name"]
    evidence: list[Value] = []
    try:
        frame = state_at(db, seq)[row["frame_id"]]
    except (KeyError, StateUnavailable):
        frame = {"locals": {}}
    node = statement(row["content_text"], row["line"])
    for name, reason in operands(kind, node, frame["locals"]).items():
        value = frame["locals"].get(name)
        if (
            not value
            or value["type"] in {"opaque", "truncated", "redacted", "ref"}
            or value.get("truncated")
        ):
            continue
        prior = db.execute(
            """SELECT seq FROM variable_changes WHERE frame_id=? AND variable_name=?
            AND seq<=? ORDER BY seq DESC LIMIT 1""",
            (row["frame_id"], name, seq),
        ).fetchone()
        evidence.append(
            {
                "name": name,
                "type": value["type"],
                "last_change": prior[0] if prior else None,
                "source_match": node is not None,
                "observed_zero": value.get("value") == 0,
                "reason": reason,
            }
        )
        if len(evidence) == 20:
            break
    if kind == "AssertionError":
        evidence.extend(repeated_decrease(db, row))
    if kind == "RecursionError" and frame.get("parent"):
        parent = db.execute(
            """SELECT p.function_name,p.entered_seq FROM frames f JOIN frames p ON f.parent_id=p.id
            WHERE f.id=? AND f.source_id=p.source_id AND f.first_line=p.first_line AND p.entered_seq IN (SELECT seq FROM events)""",
            (row["frame_id"],),
        ).fetchone()
        if parent:
            evidence.append(
                {
                    "name": parent[0],
                    "type": "activation",
                    "last_change": parent[1],
                    "source_match": False,
                    "reason": "Parent is another activation of this function",
                }
            )
    # Prefer concrete numeric evidence over a reference to the assertion's callee.
    evidence.sort(key=lambda item: not (item.get("observations") or item.get("observed_zero")))
    for item in evidence[:3]:
        if item["last_change"]:
            item["origins"] = origins(
                db, item.get("frame_id", row["frame_id"]), item["name"], item["last_change"]
            )
    return {
        "likely_cause": evidence[0]["reason"] if evidence else None,
        "seq": seq,
        "exception": kind,
        "line": row["line"],
        "source_id": row["source_id"],
        "frame_id": row["frame_id"],
        "candidates": evidence,
        "confidence": "medium" if any(e["source_match"] for e in evidence) else "low",
        "warning": "Observed context only" if evidence else "Insufficient evidence",
    }


def analyze(folder: Path) -> list[Value]:
    with reader(folder) as db:
        rows = db.execute("""SELECT e.*,x.type_name,s.content_text FROM exceptions x JOIN events e USING(seq)
            JOIN sources s ON s.id=e.source_id ORDER BY e.seq DESC LIMIT 100""")
        return [explain(db, row) for row in rows]
