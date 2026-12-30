"""Bounded call-context and binding occurrence alignment. No event number matching."""

import ast
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from pyforix.analysis.alignment import comparable, structural_changes, tokens
from pyforix.analysis.context import dependencies, statement
from pyforix.analysis.profiling import peaks
from pyforix.storage.database import reader

type Item = dict[str, Any]


def tests(db: sqlite3.Connection) -> list[Item]:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='tests'").fetchone():
        return []
    rows = [dict(r) for r in db.execute("SELECT * FROM tests ORDER BY start_seq")]
    for report in rows:
        if not report["exception_type"]:
            continue
        failure = db.execute(
            """SELECT x.seq,x.traceback_json,e.line,e.frame_id,e.source_id,s.content_text
            FROM exceptions x JOIN events e USING(seq) JOIN sources s ON e.source_id=s.id
            WHERE x.seq BETWEEN ? AND ? AND x.type_name=? ORDER BY x.seq DESC LIMIT 1""",
            (report["start_seq"], report["end_seq"], report["exception_type"]),
        ).fetchone()
        if failure:
            report["evidence"] = {k: failure[k] for k in ("seq", "line", "frame_id", "source_id")}
            report["evidence"]["traceback"] = json.loads(failure["traceback_json"])
            expr = statement(failure["content_text"], failure["line"])
            if isinstance(expr, ast.Assert):
                report["evidence"]["assertion"] = (
                    failure["content_text"].splitlines()[failure["line"] - 1].strip()
                )
    return rows


def extract(db: sqlite3.Connection) -> tuple[Item, dict[tuple[Any, ...], Item], list[str]]:
    meta = dict(db.execute("SELECT * FROM sessions").fetchone())
    meta["tests"] = [(r["node_id"], r["phase"], r["attempt"]) for r in tests(db)]
    frames: dict[str, tuple[Any, ...]] = {}
    anchor: tuple[Any, ...]
    counts: Counter[tuple[Any, ...]] = Counter()
    bindings: dict[tuple[Any, ...], Item] = {}
    warnings = []
    single = db.execute("SELECT count(DISTINCT relative_path) FROM sources").fetchone()[0] == 1
    for (
        row
    ) in db.execute("""SELECT f.*,s.relative_path FROM frames f JOIN sources s ON s.id=f.source_id
        ORDER BY entered_seq LIMIT 10001"""):
        if len(frames) >= 10000:
            warnings.append("frame limit")
            break
        parent = frames.get(row["parent_id"], ())
        if len(parent) >= 64:
            warnings.append("depth limit")
            break
        anchor = (parent, "entry" if single else row["relative_path"], row["function_name"])
        counts[anchor] += 1
        frames[row["id"]] = (*parent, (*anchor[1:], counts[anchor]))
    meta["peaks"] = peaks(db)
    meta["durations"] = {
        frames[r[0]]: (r[1], r[2])
        for r in db.execute("""
        SELECT f.id,f.entered_seq,b.elapsed_ns-a.elapsed_ns FROM frames f
        JOIN events a ON a.seq=f.entered_seq JOIN events b ON b.seq=f.exited_seq
        WHERE a.capture_status!='unsupported_suspension' ORDER BY f.entered_seq LIMIT 10000""")
        if r[0] in frames
    }
    meta["structure"] = tokens(db, frames, warnings)
    meta["frozen"] = {}
    budget = 8 << 20
    cached_seq = 0
    locals_view: Item = {}
    for n, row in enumerate(
        db.execute("""SELECT v.*,e.line,e.previous_observed_line,e.event_type,e.source_id
        FROM variable_changes v JOIN events e USING(seq) ORDER BY v.seq LIMIT 50001""")
    ):
        if n == 50000 or row["frame_id"] not in frames:
            warnings.append("alignment truncated")
            break
        anchor = (frames[row["frame_id"]], row["variable_name"])
        counts[anchor] += 1
        key = (*anchor, counts[anchor])
        if row["value_status"] not in ("known", "absent"):
            bindings[key] = {}
            continue
        if (
            row["scalar_number"] is None
            and row["type_tag"] != "null"
            and row["operation"] != "delete"
        ):
            if budget <= 0:
                bindings[key] = {}
                continue
            if cached_seq != row["seq"]:
                cached_seq = row["seq"]
                payload = db.execute(
                    "SELECT delta_blob FROM state_deltas WHERE seq=? AND valid=1", (cached_seq,)
                ).fetchone()
                checkpoint = payload is None
                if checkpoint:
                    payload = db.execute(
                        "SELECT state_blob FROM checkpoints WHERE seq=? AND complete=1",
                        (cached_seq,),
                    ).fetchone()
                locals_view = {}
                if payload:
                    budget -= len(payload[0])
                    if budget >= 0:
                        decoded = json.loads(payload[0])
                        locals_view = (
                            decoded[row["frame_id"]]["locals"] if checkpoint else decoded["set"]
                        )
            value = locals_view.get(row["variable_name"])
            frozen = comparable(value) if value else None
            if frozen is None:
                bindings[key] = {}
                continue
            meta["frozen"][key] = frozen
        bindings[key] = dict(row)
    if budget <= 0:
        warnings.append("frozen value comparison truncated")
    return meta, bindings, warnings


def compare(baseline: Path, candidate: Path, *, test: str | None = None) -> Item:
    with reader(baseline) as left, reader(candidate) as right:
        a, old, wa = extract(left)
        b, new, wb = extract(right)
        failure, linked = dependencies(right)
        versions = [
            {r[0] for r in db.execute("SELECT content_hash FROM sources LIMIT 1000")}
            for db in (left, right)
        ]
    if test is not None and any({r[0] for r in m["tests"]} != {test} for m in (a, b)):
        raise ValueError("Expected recordings for the selected test")
    incompatible = [
        k
        for k in ("python_version", "recorder_version", "mode", "config_json", "tests")
        if a[k] != b[k]
    ]
    warnings = (
        wa
        + wb
        + ["Occurrence alignment is approximate. Environment and unobserved inputs are unverified."]
    )
    if any(json.loads(m["config_json"]).get("custom_redaction") for m in (a, b)):
        warnings.append("Custom redaction names are omitted. Verify that the same policy was used.")
    if a["target_display"] == "import" or b["target_display"] == "import":
        incompatible.append("lossy import")
    if any(json.loads(m["config_json"]).get("scope_digest", "legacy") is None for m in (a, b)):
        incompatible.append("redacted capture filters")
    if versions[0] != versions[1]:
        warnings.append("Recorded source views differ")
    if not linked:
        warnings.append("No usable saved failure expression. Ranking uses occurrence context only.")
    if any("[redacted]" in t[0] for t in a["tests"] + b["tests"]):
        incompatible.append("unverified test identity")
    if (
        a["status"] != "completed"
        or b["status"] not in ("completed", "failed")
        or a.get("discarded_events")
        or b.get("discarded_events")
        or wa
        or wb
        or a["gap_count"]
        or b["gap_count"]
    ):
        incompatible.append("quality or baseline status")
    changes: list[Item] = []
    for key, r in new.items():
        l = old.get(key)
        if not r or l == {}:
            continue
        if (
            l
            and all(l[k] == r[k] for k in ("operation", "type_tag", "scalar_number"))
            and a["frozen"].get(key) == b["frozen"].get(key)
        ):
            continue
        if l and r["event_type"] == "CALL":
            incompatible.append("observed argument")
        if len(changes) < 200:
            changes.append(
                {
                    "variable": r["variable_name"],
                    "function": key[0][-1][1],
                    "baseline": l or old.get((*key[:-1], key[-1] - 1)) or None,
                    "expression_match": (r["frame_id"], r["variable_name"]) in linked
                    and failure is not None
                    and r["seq"] <= failure,
                    "candidate": r,
                    "kind": "changed" if l else "unmatched observation",
                }
            )
    missing = sum(k not in new for k in old)
    if missing:
        warnings.append(f"{missing} unmatched baseline observations")
    relevant = next((r for r in changes if r["baseline"] and r["expression_match"]), None)
    if not linked and failure is not None:
        relevant = next(
            (
                r
                for r in changes
                if r["function"] != "<module>"
                and r["baseline"]
                and r["candidate"]["seq"] <= failure
            ),
            None,
        )
    if relevant is None and failure is None:
        relevant = next((r for r in changes if r["baseline"] and r["kind"] == "changed"), None)
    performance = []
    if not incompatible:
        for path, (seq, duration) in b["durations"].items():
            if path not in a["durations"]:
                continue
            prior_seq, prior_duration = a["durations"][path]
            performance.append(
                {
                    "function": path[-1][1],
                    "baseline_seq": prior_seq,
                    "candidate_seq": seq,
                    "baseline_ns": prior_duration,
                    "candidate_ns": duration,
                    "delta_ns": duration - prior_duration,
                }
            )
        performance.sort(key=lambda x: x["delta_ns"], reverse=True)
    return {
        "timing_changes": performance[:50],
        "performance_regressions": [
            row
            for row in performance
            if row["baseline_ns"] > 0
            and row["delta_ns"] >= 1_000_000
            and row["delta_ns"] * 5 >= row["baseline_ns"]
        ][:50],
        "memory_peaks": {}
        if incompatible or not a["peaks"] or not b["peaks"]
        else {"baseline": a["peaks"], "candidate": b["peaks"]},
        "performance_warning": "Single observed intervals include recorder costs. Positive deltas are possible slowdowns. Repeat with comparable inputs.",
        "baseline_id": a["id"],
        "candidate_id": b["id"],
        "comparability": "incompatible" if incompatible else "partial",
        "incompatible": sorted(set(incompatible)),
        "alignment_quality": "partial",
        "warnings": warnings,
        "first_observed": changes[0] if changes else None,
        "candidate_divergence": None if incompatible else relevant,
        "differences": changes,
        "structural_differences": structural_changes(a["structure"], b["structure"]),
        "failure_seq": failure,
        "confidence": "medium" if relevant and linked and not incompatible else "low",
        "scope": "Known frozen bindings and structural evidence. Up to 200 differences per category. Text and containers are compared privately.",
    }
