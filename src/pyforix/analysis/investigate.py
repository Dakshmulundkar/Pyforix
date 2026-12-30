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


def origins(db: sqlite3.Connection, frame: str, name: str, seq: int) -> list[Item]:
    """Follow same-frame binding changes, stopping at gaps and unknown assignments."""
    pending: deque[tuple[str, int, int | None]] = deque([(name, seq, None)])
    seen: set[tuple[str, int]] = set()
    nodes: list[Item] = []
    while pending and len(nodes) < 32:
        key, before, parent = pending.popleft()
        if sensitive(key, ()):
            continue
        row = db.execute(
            """SELECT e.seq,e.previous_observed_line,e.event_type,v.value_status,
            v.operation,s.content_text FROM variable_changes v JOIN events e USING(seq)
            JOIN sources s ON s.id=e.source_id WHERE v.frame_id=? AND v.variable_name=?
            AND v.seq<=? ORDER BY v.seq DESC LIMIT 1""",
            (frame, key, before),
        ).fetchone()
        if not row or (key, row[0]) in seen:
            continue
        if db.execute(
            "SELECT 1 FROM events WHERE event_type='GAP' AND seq BETWEEN ? AND ? LIMIT 1",
            (row[0], before),
        ).fetchone():
            continue
        seen.add((key, row[0]))
        node: Item = {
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
            continue
        if row[3] != "known":
            continue
        stmt = statement(row[5], row[1])
        if not isinstance(stmt, (ast.Assign, ast.AugAssign, ast.AnnAssign)) or not stmt.value:
            continue
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        if not any(isinstance(t, ast.Name) and t.id == key for t in targets):
            continue
        names = references(stmt.value)
        if isinstance(stmt, ast.AugAssign):
            names.add(key)
        node["basis"] = "possible assignment"
        for source in sorted(names)[:16]:
            if not sensitive(source, ()) and len(pending) < 64:
                node["inputs"].append(source)
                pending.append((source, row[0] - 1, len(nodes) - 1))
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
            group = result.setdefault(issue["fingerprint"], {**issue, "sessions": []})
            group["sessions"].append(
                {"id": row["id"], "seq": issue["seq"], "status": row["status"]}
            )
    return sorted(result.values(), key=lambda g: -len(g["sessions"]))


def lineage(folder: Path, frame: str, name: str, seq: int) -> list[Item]:
    with reader(folder) as db:
        return origins(db, frame, name, seq)
