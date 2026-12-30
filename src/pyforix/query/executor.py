"""Compile allowlisted Lark predicates to bounded, read-only historical queries."""

import json
import math
import operator
import sqlite3
from pathlib import Path
from time import monotonic
from typing import Any

from lark import Lark, Tree, UnexpectedInput

from pyforix.recording.deltas import projection
from pyforix.storage.database import reader
from pyforix.storage.repository import state_at

PARSER = Lark(
    (Path(__file__).parent / "grammar.lark").read_text(encoding="utf-8-sig"),
    parser="lalr",
    maybe_placeholders=False,
)
DURATION = """CASE WHEN e.capture_status!='unsupported_suspension'
    AND r.event_type='RETURN' THEN (r.elapsed_ns-e.elapsed_ns)/1000000.0 END"""
FIELDS = {
    "variable": "v.variable_name",
    "function": "f.function_name",
    "value": "v.scalar_number",
    "type": "v.type_tag",
    "event": "e.event_type",
    "line": "e.line",
    "duration_ms": DURATION,
}
OPS = {
    "=": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
}
UNKNOWN = ("opaque", "truncated", "redacted", "unknown", "ref")
type Row = dict[str, Any]


class QueryError(ValueError):
    """Safe diagnostic without any user-provided text."""


def parse(text: str) -> tuple[str, list[tuple[str, str, Any]], int, str]:
    if len(text) > 1024:
        raise QueryError("Query too long")
    try:
        target, *parts = PARSER.parse(text).children
    except UnexpectedInput as exc:
        expected = sorted(
            getattr(exc, "expected", ()) or getattr(exc, "allowed", ()) or ("condition",)
        )
        raise QueryError(
            f"Invalid query at column {exc.column}. Expected {', '.join(expected)}"
        ) from None
    assert isinstance(target, Tree)
    kind = str(target.data)
    limit = 100
    if not isinstance(parts[-1], Tree):
        limit = int(str(parts.pop()))
    order = ""
    if isinstance(parts[-1], Tree) and parts[-1].data == "ordering":
        ordering = parts.pop()
        assert isinstance(ordering, Tree)
        if kind != "functions":
            raise QueryError("Order by duration requires FUNCTIONS")
        order = (
            "duration_ms DESC,"
            if str(ordering.children[0]).upper() == "DESC"
            else "duration_ms ASC,"
        )
    if not 1 <= limit <= 1000 or len(parts) > 12:
        raise QueryError("Use up to 12 predicates and LIMIT 1 through 1000")
    conditions = []
    for part in parts:
        assert isinstance(part, Tree)
        field, op, *values = map(str, part.children)
        if field.startswith("argument.") and kind != "calls":
            raise QueryError("Arguments require CALLS")
        if field == "duration_ms" and kind != "functions":
            raise QueryError("Duration requires FUNCTIONS")
        if kind == "functions" and field in ("value", "variable", "type"):
            raise QueryError("Use EVENTS for bindings")
        val: Any = None
        if not values:
            if field != "value" and not field.startswith("argument."):
                raise QueryError("Use IS with a value")
        else:
            literal = values[0]
            numeric = field in ("line", "value", "duration_ms") or field.startswith("argument.")
            if numeric == literal.startswith('"') or op not in OPS:
                raise QueryError("Type mismatch")
            try:
                val = float(literal) if numeric else json.loads(literal)
                if numeric and not math.isfinite(val):
                    raise QueryError("Invalid number")
                if not numeric:
                    val.encode("utf8")
            except (UnicodeError, json.JSONDecodeError):
                raise QueryError("Invalid literal") from None
        conditions.append((field, op.upper(), val))
    return kind, conditions, 1 if kind == "first" else limit, order


def nested(db: sqlite3.Connection, row: Row, path: list[str]) -> None:
    frame = state_at(db, row["seq"])[row["frame_id"]]
    value = frame["locals"].get(path[0], {})
    for name in path[1:]:
        if value.get("type") != "dict":
            value = {}
            break
        value = next(
            (v for k, v in value["items"] if k.get("type") == "str" and k["value"] == name), {}
        )
    if value:
        _, _, tag, scalar, status = projection("", "observed", value)
    else:
        tag, scalar, status = None, None, "unknown"
    row.update(
        variable_name=".".join(path), type_tag=tag, scalar_number=scalar, value_status=status
    )


def matches(row: Row, field: str, op: str, val: Any) -> bool:
    if op == "NULL":
        return bool(row["type_tag"] == "null" and row["value_status"] == "known")
    if op == "UNKNOWN":
        return row["value_status"] in UNKNOWN
    actual = row["scalar_number" if field == "value" else "type_tag"]
    return actual is not None and bool(OPS[op](actual, val))


def query_page(
    folder: Path, text: str, cursor: int = 0, *, pivot: int | None = None, reverse: bool = False
) -> Row:
    kind, conditions, limit, order = parse(text)
    if not 0 <= cursor <= 10000 or (cursor and kind == "first"):
        raise QueryError("Invalid cursor")
    paths = [v.split(".") for f, o, v in conditions if f == "variable" and o == "=" and "." in v]
    path = paths[0] if paths else []
    if len(paths) > 1 or len(path) > 8 or any(not s.isidentifier() for s in path):
        raise QueryError("Invalid mapping path")
    clauses = []
    params: list[Any] = []
    if pivot is not None:
        if kind != "events" or order or path or not 0 <= pivot <= 2**31:
            raise QueryError("Use a flat event condition for a breakpoint")
        clauses.append("e.seq < ?" if reverse else "e.seq > ?")
        params.append(pivot)
        limit = 1
    post = []
    bindings = kind == "first"
    if kind in ("calls", "functions"):
        clauses.append("e.event_type='CALL'")
    if kind == "functions":
        clauses.append("(" + DURATION + ") IS NOT NULL")
    for field, op, val in conditions:
        if field.startswith("argument."):
            if path or any(f.startswith("argument.") and f != field for f, _, _ in conditions):
                raise QueryError("Use one argument name per query")
            clauses.append("v.variable_name=?")
            params.append(field.split(".", 1)[1])
            field = "value"
        if field in ("value", "variable", "type"):
            bindings = True
        if path and field in ("value", "type"):
            post.append((field, op, val))
        elif op == "NULL":
            clauses.append("v.type_tag='null' AND v.value_status='known'")
        elif op == "UNKNOWN":
            clauses.append("v.value_status IN ('opaque','truncated','redacted','unknown','ref')")
        else:
            clauses.append(FIELDS[field] + " " + op + " ?")
            params.append(path[0] if field == "variable" and op == "=" and path else val)
    columns = (
        "v.variable_name,v.operation,v.scalar_number,v.value_status,v.type_tag"
        if bindings
        else "NULL AS variable_name,NULL AS scalar_number,'known' AS value_status"
    )
    join = " JOIN variable_changes v ON v.seq=e.seq" if bindings else ""
    if kind == "functions":
        join += " JOIN events r ON r.seq=f.exited_seq"
        columns += "," + DURATION + " AS duration_ms"
    sql = (
        "SELECT e.seq,e.event_type,e.frame_id,e.line,f.function_name,"
        + columns
        + " FROM events e JOIN frames f ON f.id=e.frame_id"
        + join
        + " WHERE "
        + " AND ".join(clauses)
        + " ORDER BY "
        + order
        + ("e.seq DESC" if reverse else "e.seq")
        + (",v.variable_name" if bindings else "")
        + " LIMIT ? OFFSET ?"
    )
    params.extend((257, 0) if path else (limit + 1, cursor))
    started = monotonic()
    deadline = started + 0.5
    items = []
    scanned = 0
    with reader(folder) as db:
        db.set_progress_handler(lambda: int(monotonic() > deadline), 1000)
        try:
            for raw in db.execute(sql, params):
                scanned += 1
                if monotonic() > deadline or (path and scanned > 256):
                    raise QueryError("Query budget exceeded. Narrow the scope")
                row = dict(raw)
                if path:
                    nested(db, row, path)
                    if not all(matches(row, *term) for term in post):
                        continue
                items.append(row)
                if len(items) > limit + (cursor if path else 0):
                    break
        except sqlite3.OperationalError as exc:
            raise QueryError("Query budget exceeded") from exc
    if path:
        items = items[cursor:]
    more = len(items) > limit and kind != "first"
    warnings = []
    if more and cursor + limit > 10000:
        warnings.append("Cursor budget reached")
    if path:
        warnings.append("Observed mapping snapshots only. Missing fields are unknown.")
    return {
        "items": items[:limit],
        "limit": limit,
        "next_cursor": cursor + limit if more and cursor + limit <= 10000 else None,
        "warnings": warnings,
        "rows_read": scanned,
        "elapsed_ms": round(1000 * (monotonic() - started), 3),
    }


def query(folder: Path, text: str) -> list[Row]:
    return list(query_page(folder, text)["items"])
