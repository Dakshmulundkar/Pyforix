"""Bounded evidence from recorded lines only. No source evaluation or live lookups."""

import ast
import sqlite3
from collections import deque


def statement(text: str | None, line: int | None) -> ast.stmt | None:
    if not text or not line:
        return None
    try:
        source = text.splitlines()[line - 1].strip()
        if len(source) > 1024:
            return None
        tree = ast.parse(source)
        return tree.body[0] if len(tree.body) == 1 else None
    except (SyntaxError, ValueError, IndexError, RecursionError):
        return None


def references(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def dependencies(db: sqlite3.Connection) -> tuple[int | None, set[tuple[str, str]]]:
    """Walk back through observed assignments and directly called returns."""
    last = db.execute("""SELECT e.seq,e.frame_id,s.content_text,e.line
        FROM exceptions x JOIN events e USING(seq) JOIN sources s ON s.id=e.source_id
        ORDER BY x.seq DESC LIMIT 1""").fetchone()
    if not last:
        return None, set()
    failure = statement(last[2], last[3])
    if not failure:
        return last[0], set()
    wanted: set[tuple[str, str]] = set()
    pending: deque[tuple[str, int, ast.AST]] = deque([(last[1], last[0], failure)])
    visited = set()
    budget = 128
    while pending and budget > 0:
        fid, seq, node = pending.popleft()
        for name in sorted(references(node)):
            key = (fid, name, seq)
            if key in visited:
                continue
            visited.add(key)
            budget -= 1
            if budget < 0:
                break
            wanted.add((fid, name))
            change = db.execute(
                """SELECT e.seq,e.previous_observed_line,s.content_text
                FROM variable_changes v JOIN events e USING(seq) JOIN sources s ON s.id=e.source_id
                WHERE v.frame_id=? AND v.variable_name=? AND v.seq<=? ORDER BY v.seq DESC LIMIT 1""",
                (fid, name, seq),
            ).fetchone()
            if change:
                assignment = statement(change[2], change[1])
                if (
                    isinstance(assignment, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                    and assignment.value
                ):
                    pending.append((fid, change[0] - 1, assignment.value))
        for call in ast.walk(node):
            if budget <= 0:
                break
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                budget -= 1
                child = db.execute(
                    """SELECT f.id,e.seq,s.content_text,e.line FROM frames f
                    JOIN events e ON e.seq=f.exited_seq JOIN sources s ON s.id=f.source_id
                    WHERE f.parent_id=? AND f.function_name=? AND f.exited_seq<=?
                    ORDER BY f.exited_seq DESC LIMIT 1""",
                    (fid, call.func.id, seq),
                ).fetchone()
                if child:
                    result = statement(child[2], child[3])
                    if isinstance(result, ast.Return):
                        pending.append((child[0], child[1], result))
    return last[0], wanted
