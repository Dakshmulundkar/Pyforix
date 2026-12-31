"""Bounded, local evidence. No evaluation or access to current project sources."""

import ast
import hashlib
import json
import sqlite3
from collections import deque
from pathlib import Path
from typing import Any

from pyforix.analysis.context import references, statement
from pyforix.security.redaction import sensitive
from pyforix.storage.database import reader

type Item = dict[str, Any]


def direct_input(
    db: sqlite3.Connection, frame: str, name: str, seq: int
) -> tuple[str, str, int] | None:
    """One positional name passed to an unambiguous simple call."""
    row = db.execute(
        """SELECT f.parent_id,f.function_name,f.first_line,s.content_text,
        p.seq,p.line,c.content_text FROM frames f JOIN sources s ON s.id=f.source_id
        JOIN events p ON p.frame_id=f.parent_id AND p.seq=?
        JOIN sources c ON c.id=p.source_id WHERE f.id=? AND p.event_type='LINE'""",
        (seq - 1, frame),
    ).fetchone()
    if not row or not row[2] or not row[3]:
        return None
    stmt = statement(row[6], row[5])
    if not isinstance(stmt, (ast.Assign, ast.Return, ast.Expr)) or not isinstance(
        stmt.value, ast.Call
    ):
        return None
    call = stmt.value
    if (
        not isinstance(call.func, ast.Name)
        or call.func.id != row[1]
        or call.keywords
        or any(not isinstance(a, ast.Name) for a in call.args)
    ):
        return None
    try:
        header = row[3].splitlines()[row[2] - 1].strip()
        fn = ast.parse(header + "\n    pass").body[0]
    except (SyntaxError, IndexError, RecursionError, ValueError):
        return None
    if (
        not isinstance(fn, ast.FunctionDef)
        or fn.name != row[1]
        or fn.args.posonlyargs
        or len(fn.args.args) != len(call.args)
    ):
        return None
    for param, arg in zip(fn.args.args, call.args, strict=True):
        if param.arg == name and isinstance(arg, ast.Name):
            return row[0], arg.id, row[4]
    return None


def origins(db: sqlite3.Connection, frame: str, name: str, seq: int) -> list[Item]:
    """Follow binding changes and simple direct calls, stopping at gaps and unknown assignments."""
    pending: deque[tuple[str, str, int, int | None]] = deque([(frame, name, seq, None)])
    seen: set[tuple[str, int]] = set()
    nodes: list[Item] = []
    while pending and len(nodes) < 32:
        frame, key, before, parent = pending.popleft()
        if sensitive(key, ()):
            continue
        row = db.execute(
            """SELECT e.seq,e.previous_observed_line,e.event_type,v.value_status,
            v.operation,s.content_text FROM variable_changes v JOIN events e USING(seq)
            JOIN sources s ON s.id=e.source_id WHERE v.frame_id=? AND v.variable_name=?
            AND v.seq<=? ORDER BY v.seq DESC LIMIT 1""",
            (frame, key, before),
        ).fetchone()
        if not row or (key, row[0]) in seen or (parent is not None and row[3] != "known"):
            continue
        if db.execute(
            "SELECT 1 FROM events WHERE (event_type='GAP' OR capture_status='capture_error') AND seq BETWEEN ? AND ? LIMIT 1",
            (row[0], before),
        ).fetchone():
            continue
        seen.add((key, row[0]))
        node: Item = {
            "frame": frame,
            "name": key,
            "seq": row[0],
            "line": row[1],
            "operation": row[4],
            "parent": parent,
            "inputs": [],
            "basis": "observed change",
        }
        nodes.append(node)
        if row[2] == "CALL":
            node["basis"] = "frame entry"
            if row[3] == "known" and (source_arg := direct_input(db, frame, key, row[0])):
                caller, arg, at = source_arg
                if not sensitive(arg, ()):
                    node["basis"] = "possible direct argument"
                    pending.append((caller, arg, at, len(nodes) - 1))
            continue
        if row[3] != "known":
            continue
        stmt = statement(row[5], row[1])
        if not isinstance(stmt, (ast.Assign, ast.AugAssign, ast.AnnAssign)) or not stmt.value:
            continue
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        if not any(isinstance(t, ast.Name) and t.id == key for t in targets):
            continue
        if isinstance(stmt.value, ast.Call):
            call = stmt.value
            if isinstance(call.func, ast.Name) and not isinstance(stmt, ast.AugAssign):
                child = db.execute(
                    """SELECT f.id,e.seq,s.content_text,e.line FROM frames f
                    JOIN events e ON e.seq=f.exited_seq JOIN sources s ON s.id=f.source_id
                    JOIN events p ON p.seq=f.entered_seq-1 AND p.frame_id=f.parent_id
                    WHERE f.parent_id=? AND f.function_name=? AND f.exited_seq=? AND p.line=?
                    AND e.event_type='RETURN'""",
                    (frame, call.func.id, row[0] - 1, row[1]),
                ).fetchone()
                if child:
                    returned = statement(child[2], child[3])
                    if isinstance(returned, ast.Return) and isinstance(returned.value, ast.Name):
                        node["basis"] = "possible direct return"
                        pending.append((child[0], returned.value.id, child[1], len(nodes) - 1))
            continue
        names = references(stmt.value)
        if isinstance(stmt, ast.AugAssign):
            names.add(key)
        node["basis"] = "possible assignment"
        for source in sorted(names)[:16]:
            if not sensitive(source, ()) and len(pending) < 64:
                node["inputs"].append(source)
                pending.append((frame, source, row[0] - 1, len(nodes) - 1))
    return nodes


def signature(db: sqlite3.Connection) -> Item | None:
    # Group the most recent exception location without storing messages or values.
    row = db.execute("""SELECT x.type_name,s.relative_path,f.function_name,e.line,e.seq
        FROM exceptions x JOIN events e USING(seq) JOIN frames f ON f.id=e.frame_id
        JOIN sources s ON s.id=e.source_id ORDER BY x.seq DESC LIMIT 1""").fetchone()
    if not row:
        return None
    digest = hashlib.sha256(json.dumps(row[:4]).encode()).hexdigest()[:24]
    return {
        "fingerprint": digest,
        "exception": row[0],
        "file": row[1],
        "function": row[2],
        "line": row[3],
        "seq": row[4],
    }


def groups(rows: list[Item]) -> list[Item]:
    result: dict[str, Item] = {}
    for row in rows:
        if issue := row.get("issue"):
            project = row.get("context", {}).get("project", "")
            group = result.setdefault(
                project + "/" + issue["fingerprint"], {**issue, "project": project, "sessions": []}
            )
            group["first_seen"] = min(
                str(group.get("first_seen", row.get("created_at", ""))),
                str(row.get("created_at", "")),
            )
            group["last_seen"] = max(group.get("last_seen", ""), row.get("created_at", ""))
            group["sessions"].append(
                {"id": row["id"], "seq": issue["seq"], "status": row["status"]}
            )
    return sorted(result.values(), key=lambda g: -len(g["sessions"]))


def lineage(folder: Path, frame: str, name: str, seq: int) -> list[Item]:
    with reader(folder) as db:
        return origins(db, frame, name, seq)
