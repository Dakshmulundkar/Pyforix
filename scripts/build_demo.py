"""Generate the static read-only model from reviewed local examples."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from pyforix.analysis.comparison import compare
from pyforix.analysis.exceptions import analyze
from pyforix.analysis.profiling import metrics
from pyforix.storage.database import DATABASE, reader
from pyforix.storage.repository import state_at

ROOT = Path(__file__).resolve().parents[1]


def generate(folder: Path) -> dict[str, object]:
    (folder / "pyforix.toml").write_text("[recording]\ncapture_source=true\nsample_interval=1")
    examples = {
        "Withdrawal": ("banking/buggy.py", 1),
        "Fixed withdrawal": ("banking/fixed.py", 0),
        "Tax baseline": ("regression/baseline.py", 0),
        "Tax regression": ("regression/candidate.py", 1),
        "Division": ("exception/divide.py", 1),
    }
    sessions = []
    paths = {}
    for title, (file, expected) in examples.items():
        home = folder / title
        target = ROOT / "examples" / file
        run = subprocess.run(
            [sys.executable, "-m", "pyforix", "record", target, "--memory"],
            cwd=folder,
            env={**os.environ, "PYFORIX_HOME": str(home)},
            capture_output=True,
            check=False,
        )
        if run.returncode != expected:
            raise RuntimeError("unexpected demo outcome")
        path = next(home.rglob(DATABASE)).parent
        paths[title] = path
        rows = []
        with reader(path) as db:
            source = db.execute("SELECT content_text FROM sources").fetchone()[0]
            for r in db.execute("""SELECT e.seq,e.line,e.phase,e.event_type,e.frame_id,f.function_name,x.type_name
                FROM events e JOIN frames f ON f.id=e.frame_id LEFT JOIN exceptions x USING(seq) ORDER BY e.seq"""):
                values = state_at(db, r["seq"])[r["frame_id"]]["locals"]
                scalars = {
                    k: v["value"]
                    for k, v in values.items()
                    if k in {"amount", "balance", "rate", "denominator", "numerator"}
                    and v["type"] in ("int", "float")
                }
                rows.append(dict(r, values=scalars))
        sessions.append(
            {
                "title": title,
                "source": source,
                "file": file,
                "events": rows,
                "findings": analyze(path),
                "samples": metrics(path)["samples"],
            }
        )
    diff = compare(paths["Tax baseline"], paths["Tax regression"])
    return {"schema": 1, "sessions": sessions, "tax": diff["candidate_divergence"]}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        data = generate(Path(tmp).resolve())
    dest = ROOT / "demo" / "manifest.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(data, indent=2), encoding="utf8")
