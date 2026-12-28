"""Generate a single comparison after the workflow checks the trusted revision."""

import argparse
import re
from pathlib import Path

from pyforix.analysis.comparison import tests
from pyforix.reporting.reports import generate
from pyforix.storage.catalog import session_root
from pyforix.storage.database import reader


def select(directory: Path, *, baseline: bool) -> Path:
    files = list(directory.glob("*/recording.sqlite3"))
    if len(files) != 1:
        raise ValueError("Expected exactly one selected test recording")
    folder = files[0].parent
    with reader(folder) as db:
        status = db.execute("SELECT status FROM sessions").fetchone()[0]
        rows = tests(db)
        if status not in ("completed", "failed") or not rows:
            raise ValueError("Incomplete recording")
        if baseline and (
            status != "completed"
            or {r["phase"] for r in rows} != {"setup", "call", "teardown"}
            or any(r["outcome"] != "passed" for r in rows)
        ):
            raise ValueError("Baseline must have passed all three phases")
    return folder


def revision(value: str) -> str:
    if not re.fullmatch("[a-f0-9]{40}", value):
        raise argparse.ArgumentTypeError("Expected a commit SHA")
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--revision", type=revision, required=True)
    parser.add_argument("--good-revision", type=revision, required=True)
    args = parser.parse_args()
    base = select(args.baseline.resolve() / "sessions", baseline=True)
    candidate = select(session_root(), baseline=False)
    if candidate == base or args.revision == args.good_revision:
        raise ValueError("Expected distinct revisions and recordings")
    generate(candidate, base, args.output, revisions=(args.good_revision, args.revision))


if __name__ == "__main__":
    main()
