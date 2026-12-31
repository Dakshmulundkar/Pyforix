"""Deliberately restricted sanitized JSON interchange for synchronous sessions."""

import hashlib
import json
import math
import re
import tempfile
from pathlib import Path
from typing import Any

from pyforix.config import RecordingConfig
from pyforix.instrumentation.tracer import PHASES
from pyforix.models import Event, Observation
from pyforix.recording.deltas import State, apply
from pyforix.recording.serializer import encode
from pyforix.recording.writer import Writer
from pyforix.security.redaction import sensitive
from pyforix.storage.catalog import new_folder, session_root
from pyforix.storage.database import lease, reader, writable

MAX_BYTES = 8 << 20
MAX_ROWS = 10000


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid or oversized portable recording")


def scalar(value: Any) -> dict[str, Any]:
    """Keep exact numeric observations. Omit free text and complex payloads."""
    require(type(value) is dict)
    tag = value.get("type")
    x = value.get("value")
    if tag == "null":
        return {"type": "null"}
    if (
        tag == "bool"
        and type(x) is bool
        or tag == "float"
        and type(x) is float
        and math.isfinite(x)
        or tag == "int"
        and type(x) is int
        and x.bit_length() <= 2048
    ):
        return {"type": tag, "value": x}
    return {"type": "redacted", "reason": "portable_policy"}


def export_json(folder: Path) -> bytes:
    rows: list[list[Any]] = []
    size = 0
    with reader(folder) as db:
        session = db.execute("SELECT * FROM sessions").fetchone()
        require(not dict(session).get("discarded_events"))
        require(
            session["status"] in ("completed", "failed")
            and session["last_committed_seq"] <= MAX_ROWS + 1
        )
        state: State = {}
        for row in db.execute("""SELECT e.*,f.function_name,f.parent_id,s.relative_path,x.type_name,
            c.state_blob,d.delta_blob,d.valid
            FROM events e JOIN frames f ON f.id=e.frame_id JOIN sources s ON s.id=e.source_id
            LEFT JOIN checkpoints c ON c.seq=e.seq AND c.codec='json' AND c.complete=1 AND c.model_version=1
            LEFT JOIN state_deltas d ON d.seq=e.seq AND d.codec='json' AND d.model_version IN (1,2)
            LEFT JOIN exceptions x ON x.seq=e.seq ORDER BY e.seq"""):
            require(row["event_type"] in ("CALL", "LINE", "EXCEPTION", "RETURN"))
            require(row["thread_id"] == "t1" and row["capture_status"] != "unsupported_suspension")
            require(row["seq"] == len(rows) + 1)
            if row["state_blob"] is not None:
                state = json.loads(row["state_blob"])
            else:
                require(row["valid"] == 1)
                apply(state, json.loads(row["delta_blob"]))
            frame = state[row["frame_id"]]
            data = [
                row[k]
                for k in (
                    "elapsed_ns",
                    "event_type",
                    "frame_id",
                    "parent_id",
                    "relative_path",
                    "function_name",
                    "line",
                    "type_name",
                )
            ]
            data.append({k: scalar(v) for k, v in frame["locals"].items() if not sensitive(k, ())})
            size += len(encode(data))
            require(size < MAX_BYTES)
            rows.append(data)
        payload = [1, session["status"], rows]
    result = encode({"payload": payload, "sha256": hashlib.sha256(encode(payload)).hexdigest()})
    require(len(result) <= MAX_BYTES)
    parse(result)  # Never advertise an export that our own reader cannot open.
    return result


def valid_name(value: Any) -> bool:
    return type(value) is str and 0 < len(value) <= 256 and value.isprintable()


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    record = dict(pairs)
    require(len(record) == len(pairs))
    return record


def parse(raw: bytes) -> tuple[str, list[Observation]]:
    require(len(raw) <= MAX_BYTES)
    require(raw.count(b"[") + raw.count(b"{") < 250000)
    doc = json.loads(raw, object_pairs_hook=unique_keys)
    require(type(doc) is dict and set(doc) == {"payload", "sha256"})
    payload = doc["payload"]
    require(hashlib.sha256(encode(payload)).hexdigest() == doc["sha256"])
    require(type(payload) is list and len(payload) == 3)
    version, status, rows = payload
    require(type(version) is int and version == 1 and status in ("completed", "failed"))
    require(type(rows) is list and len(rows) <= MAX_ROWS)
    events = []
    stack: list[str] = []
    seen = set()
    names = {}
    lines: dict[str, int | None] = {}
    active_sizes: dict[str, int] = {}
    checkpoint_total = 0
    elapsed = 0
    for seq, r in enumerate(rows, 1):
        require(type(r) is list and len(r) == 9)
        ns, kind, fid, parent, path, fn, line, exc, bindings = r
        require(type(ns) is int and elapsed <= ns < 2**63)
        elapsed = ns
        require(kind in ("CALL", "LINE", "RETURN", "EXCEPTION"))
        require(valid_name(fid) and re.fullmatch(r"f[0-9]{1,9}", fid) is not None)
        require(
            valid_name(path)
            and not any(c in path for c in ":\\")
            and all(p not in (".", "..", "") for p in path.split("/"))
        )
        require(valid_name(fn) and (line is None or type(line) is int and 0 <= line < 2**31))
        require(valid_name(exc) if kind == "EXCEPTION" else exc is None)
        if kind == "CALL":
            require(
                fid not in seen
                and len(stack) < 128
                and (parent is None or bool(stack) and parent == stack[-1])
            )
            stack.append(fid)
            seen.add(fid)
            names[fid] = (parent, path, fn)
        require(bool(stack) and stack[-1] == fid and names[fid] == (parent, path, fn))
        if kind == "RETURN":
            stack.pop()
        require(type(bindings) is dict and len(bindings) <= 500)
        for key, val in bindings.items():
            require(valid_name(key) and not sensitive(key, ()) and scalar(val) == val)
        frozen = encode(bindings)
        require(len(frozen) <= 65536)
        active_sizes[fid] = len(frozen)
        require(sum(active_sizes.values()) <= 1024**2)
        if seq == 1 or seq % 100 == 0:
            checkpoint_total += sum(active_sizes.values())
            require(checkpoint_total <= MAX_BYTES)
        if kind == "RETURN":
            del active_sizes[fid]
        event = Event(
            kind,
            PHASES[kind.lower()],
            fid,
            parent,
            path,
            fn,
            line,
            lines.get(fid),
            "partial",
            exc,
            (),
            frozen,
            scope_complete=False,
        )
        lines[fid] = line
        events.append(Observation(seq, ns, event))
    require(not stack)
    return status, events


def import_json(raw: bytes) -> str:
    try:
        status, events = parse(raw)
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("invalid portable recording") from exc
    dest = session_root()
    require(dest.resolve() == dest)
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        folder = new_folder(Path(stage))
        persist(folder, status, events)
        final = dest / folder.name
        require(not final.exists() and final.resolve() == final)
        folder.rename(final)
        return final.name


def persist(folder: Path, status: str, events: list[Observation]) -> None:
    writer = Writer(folder, RecordingConfig(), "import")
    with lease(folder), writable(folder, create=True) as db:
        writer.initialize(db)
        writer.outcome = status
        writer.elapsed = events[-1].elapsed_ns if events else 0
        writer.accepted = len(events)
        for offset in range(0, len(events), 128):
            writer.commit(db, events[offset : offset + 128])
            if writer.failure:
                raise ValueError("import exceeded budget")
        writer.finalize(db)
