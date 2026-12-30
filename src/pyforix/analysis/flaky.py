"""Explicit serial experiments with a fresh Python process and temp root per attempt."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from pyforix.analysis.comparison import compare, tests
from pyforix.storage.catalog import folder_for, summary
from pyforix.storage.database import lease, reader, writable


def experiment(node: str, runs: int = 10, timeout: int = 60) -> dict[str, Any]:
    file = Path(node.split("::", 1)[0]).resolve()
    if (
        not 1 <= runs <= 50
        or not 1 <= timeout <= 600
        or not file.is_file()
        or file.suffix != ".py"
        or not file.is_relative_to(Path.cwd())
        or node.startswith("-")
        or "::" not in node
    ):
        raise ValueError("choose one local pytest node")
    attempts: list[dict[str, Any]] = []
    python = sys.executable
    env = {**os.environ, "PYTEST_ADDOPTS": ""}
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        # Like multiprocessing on Windows, bypass the venv redirector. A timeout
        # must kill the interpreter holding SQLite open, not just its launcher.
        python = getattr(sys, "_base_executable", None) or sys.executable
        env["__PYVENV_LAUNCHER__"] = sys.executable
    for i in range(runs):
        with tempfile.TemporaryDirectory() as tmp:
            # Expand Windows short names before pytest and the reader share this root.
            root = Path(tmp).resolve(strict=True)
            output = root / "results"
            seed = str(i + 1)
            command = [
                python,
                "-m",
                "pytest",
                "-q",
                "-p",
                "pyforix.integrations.pytest_plugin",
                "--pyforix",
                "--pyforix-output",
                str(output),
                "--basetemp",
                str(root / "pytest"),
                node,
            ]
            try:
                run = subprocess.run(
                    command,
                    timeout=timeout,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env={**env, "PYTHONHASHSEED": seed},
                )
            except subprocess.TimeoutExpired:
                attempts.append({"attempt": i + 1, "seed": seed, "outcome": "timeout"})
                continue
            paths = list(output.glob("sessions/*/recording.sqlite3"))
            entry: dict[str, Any] = {
                "attempt": i + 1,
                "seed": seed,
                "exit_code": run.returncode,
                "outcome": "error",
            }
            if len(paths) == 1:
                path = paths[0].parent
                with reader(path) as db:
                    phases = tests(db)
                key = summary(path)["id"]
                dest = folder_for(key)
                dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if dest.resolve() != dest or dest.exists():
                    raise ValueError("invalid destination")
                import shutil

                shutil.copytree(path, dest)
                outcome = (
                    "failed"
                    if run.returncode == 1
                    else "passed"
                    if run.returncode == 0
                    else "error"
                )
                if outcome == "passed" and any(
                    p["outcome"] in ("skipped", "xfail") for p in phases
                ):
                    outcome = "skipped"
                entry.update(session=key, outcome=outcome)
            attempts.append(entry)
    good = next((a["session"] for a in attempts if a["outcome"] == "passed"), None)
    bad = next((a["session"] for a in attempts if a["outcome"] == "failed"), None)
    counts = {
        kind: sum(a["outcome"] == kind for a in attempts)
        for kind in ("passed", "failed", "skipped", "timeout", "error")
    }
    groups: dict[tuple[str, ...], list[int]] = {}
    first = None
    if good and bad:
        for run_info in attempts:
            if run_info["outcome"] != "failed":
                continue
            diff = compare(folder_for(good), folder_for(run_info["session"]))
            if first is None:
                first = diff
            hit = diff["candidate_divergence"]
            key = (
                (diff["comparability"], hit["function"], hit["variable"])
                if hit
                else (diff["comparability"],)
            )
            groups.setdefault(key, []).append(run_info["attempt"])
    result: dict[str, Any] = {
        "attempts": attempts,
        "counts": counts,
        "comparison": first,
        "clusters": [
            {"comparability": k[0], "binding": list(k[1:]), "failed_attempts": v}
            for k, v in groups.items()
        ],
        "warning": "Separate processes with varied hash seeds. External effects and other random sources are not isolated.",
    }

    # Persist only trial metadata. Full comparisons are recomputed on demand.
    encoded = json.dumps({k: v for k, v in result.items() if k != "comparison"})
    for attempt in attempts:
        if "session" in attempt:
            folder = folder_for(attempt["session"])
            with lease(folder), writable(folder, create=False) as db, db:
                db.execute("CREATE TABLE experiment(summary TEXT NOT NULL)")
                db.execute("INSERT INTO experiment VALUES(?)", (encoded,))
    return result
