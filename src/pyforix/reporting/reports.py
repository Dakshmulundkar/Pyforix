import hashlib
import html
import json
from pathlib import Path
from typing import Any

from pyforix import __version__
from pyforix.analysis.comparison import compare, tests
from pyforix.storage.database import reader


def describe(folder: Path) -> dict[str, Any]:
    with reader(folder) as db:
        row = db.execute("SELECT * FROM sessions").fetchone()
        data = {
            k: row[k]
            for k in (
                "id",
                "status",
                "outcome",
                "exit_code",
                "python_version",
                "mode",
                "last_committed_seq",
                "gap_count",
                "partial_count",
                "dropped_events",
            )
        }
        data["elapsed_ns"] = db.execute("SELECT max(elapsed_ns) FROM events").fetchone()[0]
        data["tests"] = [
            {
                k: r[k]
                for k in ("phase", "attempt", "outcome", "duration_ns", "start_seq", "end_seq")
            }
            for r in tests(db)
        ]
        data["exceptions"] = [
            r[0] for r in db.execute("SELECT seq FROM exceptions ORDER BY seq LIMIT 100")
        ]
        data["source_versions"] = [
            r[0] for r in db.execute("SELECT content_hash FROM sources LIMIT 100")
        ]
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_samples'").fetchone():
            data["memory"] = dict(
                db.execute(
                    "SELECT count(*) AS samples,max(rss_bytes) AS max_rss_bytes,max(python_peak_bytes) AS peak_python_bytes FROM memory_samples"
                ).fetchone()
            )
        return data


def generate(
    folder: Path, base: Path | None, output: Path, *, revisions: tuple[str, str] | None = None
) -> dict[str, Any]:
    report = {
        "schema": 1,
        "version": __version__,
        "candidate": describe(folder),
        "command": "pyforix analyze " + folder.name,
        "warning": "Review before sharing. Raw variables, source and test names omitted.",
    }
    if revisions:
        import re

        if not base or not all(re.fullmatch("[a-f0-9]{40}", s) for s in revisions):
            raise ValueError("Invalid revision")
        report["revisions"] = {"baseline": revisions[0], "candidate": revisions[1]}
    if base:
        info = compare(base, folder)
        report["baseline"] = describe(base)
        hit = info["candidate_divergence"]
        report["comparison"] = {
            "comparability": info["comparability"],
            "warnings": info["warnings"],
            "incompatible": info["incompatible"],
            "confidence": info["confidence"],
            "scope": info["scope"],
            "difference_count_bounded": len(info["differences"])
            + len(info["structural_differences"]),
            "structure_count_bounded": len(info["structural_differences"]),
            "evidence": {
                side: {k: hit[side][k] for k in ("seq", "line", "source_id")}
                for side in ("baseline", "candidate")
            }
            if hit
            else None,
        }
    raw = json.dumps(report, sort_keys=True, indent=2)
    md = (
        "# PyForix execution report\n\nObserved outcomes and event references. Differences require investigation.\n\n    "
        + raw.replace("\n", "\n    ")
        + "\n"
    )
    page = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>PyForix report</title><h1>Execution evidence</h1><pre>'
        + html.escape(raw)
        + "</pre></html>"
    )
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    hashes = []
    for suffix, text in (("json", raw), ("md", md), ("html", page)):
        data = text.encode()
        (output / ("report." + suffix)).write_bytes(data)
        hashes.append(hashlib.sha256(data).hexdigest() + "  report." + suffix)
    (output / "SHA256SUMS").write_bytes(("\n".join(hashes) + "\n").encode())
    return report
