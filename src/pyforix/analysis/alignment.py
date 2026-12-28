"""Collect bounded structural evidence alongside scalar binding comparisons."""

import ast
import sqlite3
from collections import Counter
from typing import Any

from pyforix.analysis.context import statement
from pyforix.recording.serializer import encode

type Key = tuple[Any, ...]
type Item = dict[str, Any]


def semantic_line(source: str, line: int) -> str | None:
    node = statement(source, line)
    if not node:
        return None
    # Retain statement structure and identifier names across edits to literals.
    for child in ast.walk(node):
        if isinstance(child, ast.Constant):
            child.value = None
    try:
        return ast.dump(node)
    except RecursionError:
        return None


def tokens(db: sqlite3.Connection, frames: dict[str, Key], warnings: list[str]) -> dict[Key, Item]:
    result: dict[Key, Item] = {}
    counts: Counter[Key] = Counter()
    key: Key
    cache: dict[Key, str | None] = {}
    sources: dict[int, str] = {}
    for row in db.execute(
        "SELECT id,content_text FROM sources WHERE content_text IS NOT NULL LIMIT 100"
    ):
        sources[row[0]] = row[1]
    for n, r in enumerate(
        db.execute("""SELECT e.seq,e.frame_id,e.source_id,e.event_type,e.line,x.type_name FROM events e
        LEFT JOIN exceptions x USING(seq) WHERE e.frame_id IS NOT NULL ORDER BY e.seq LIMIT 100001""")
    ):
        if n == 100000 or r["frame_id"] not in frames:
            warnings.append("event alignment truncated")
            break
        kind = r["event_type"]
        context = frames[r["frame_id"]]
        anchor = None
        if kind == "LINE":
            site = (r["source_id"], r["line"])
            if site[0] not in sources:
                continue
            if site not in cache:
                if len(cache) >= 2048:
                    continue
                cache[site] = semantic_line(sources[site[0]], site[1])
            anchor = cache[site]
            if anchor is None:
                continue
        if len(result) >= 25000:
            warnings.append("structural evidence truncated")
            break
        key = (context, kind, anchor)
        counts[key] += 1
        result[(*key, counts[key])] = {**dict(r), "function": context[-1][1]}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='findings'").fetchone():
        for finding in db.execute("SELECT seq,name,result FROM findings ORDER BY id LIMIT 1000"):
            key = ("invariant", finding["name"])
            counts[key] += 1
            result[(*key, counts[key])] = {
                "seq": finding["seq"],
                "event_type": "INVARIANT",
                "type_name": finding["result"],
                "function": finding["name"],
            }
    return result


def structural_changes(old: dict[Key, Item], new: dict[Key, Item]) -> list[Item]:
    changes = []
    for key, point in new.items():
        prev = old.get(key)
        if prev is None or point["type_name"] != prev["type_name"]:
            changes.append(
                {"kind": "changed" if prev else "added", "baseline": prev, "candidate": point}
            )
            if len(changes) >= 200:
                return changes
    for key, point in old.items():
        if key not in new:
            changes.append({"kind": "removed", "baseline": point, "candidate": None})
            if len(changes) >= 200:
                break
    return changes


def known(value: Any) -> bool:
    if type(value) is list:
        return all(known(v) for v in value)
    if type(value) is dict:
        return (
            value.get("type") not in ("ref", "redacted", "opaque", "truncated")
            and not value.get("truncated")
            and all(known(v) for v in value.values())
        )
    return True


def comparable(value: Item) -> bytes | None:
    """Snapshot-local IDs have no meaning between recordings. Never emit raw text."""
    if not known(value):
        return None

    def normalize(v: Any) -> Any:
        if type(v) is dict:
            return {k: normalize(item) for k, item in v.items() if k != "object_ref"}
        if type(v) is list:
            return [normalize(item) for item in v]
        return v

    return encode(normalize(value))
