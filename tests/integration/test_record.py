import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pyforix.storage.database import reader
from pyforix.storage.repository import state_at

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def record(tmp_path, *args):
    home = tmp_path / "private"
    run = subprocess.run(
        [sys.executable, "-m", "pyforix", "record", *args],
        cwd=tmp_path,
        env={**os.environ, "PYFORIX_HOME": str(home)},
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    files = list(home.glob("sessions/*/recording.sqlite3"))
    assert len(files) == 1, run.stderr
    folder = files[0].parent
    assert all(b"CANARY" not in p.read_bytes() for p in folder.iterdir())
    meta = json.loads((folder / "manifest.json").read_bytes())
    rows = []
    with reader(folder) as db:
        session = db.execute("SELECT * FROM sessions").fetchone()
        assert session["exit_code"] == run.returncode
        assert session["status"] == meta["status"]
        for (
            r
        ) in db.execute("""SELECT e.*,f.parent_id AS parent_frame_id,f.function_name AS function,
            s.relative_path AS source,x.type_name AS exception_type,x.traceback_json
            FROM events e LEFT JOIN frames f ON e.frame_id=f.id LEFT JOIN sources s ON e.source_id=s.id
            LEFT JOIN exceptions x ON x.seq=e.seq ORDER BY e.seq"""):
            row = dict(r, session_id=session["id"], schema_version=meta["schema_version"])
            if r["frame_id"]:
                row["locals"] = state_at(db, r["seq"])[r["frame_id"]]["locals"]
            else:
                row.pop("source")
                row.update(outcome=session["outcome"], reason=session["reason"])
            if r["traceback_json"]:
                row["traceback"] = json.loads(r["traceback_json"])
            rows.append(row)
        assert len(rows) == session["last_committed_seq"] == meta["last_committed_seq"]
    assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
    assert all(r["session_id"] == files[0].parent.name and r["schema_version"] == 1 for r in rows)
    times = [r["elapsed_ns"] for r in rows]
    assert times == sorted(times)
    assert rows[-1]["event_type"] == "SESSION_END"
    return run, rows


@pytest.mark.parametrize(
    ("filename", "expected", "code"),
    [("buggy", [10000, 10000, 8000, 6000], 1), ("fixed", [10000, 10000, 8000], 0)],
)
def test_withdraw(tmp_path, filename, expected, code):
    target = EXAMPLES / f"banking/{filename}.py"
    run, rows = record(tmp_path, target)
    assert run.returncode == code
    assert rows[-1]["outcome"] == ("failed" if code else "completed")
    events = [r for r in rows if r.get("function") == "withdraw"]
    assert events[0]["event_type"] == "CALL"
    assert events[-1]["event_type"] == "RETURN"
    lines = events[1:-1]
    assert all(r["phase"] == "before_line" for r in lines)
    assert [r["locals"]["balance"]["value"] for r in lines] == expected
    assert [r["previous_observed_line"] for r in events[1:]] == [r["line"] for r in events[:-1]]
    assert [r["exception_type"] for r in rows if r["event_type"] == "EXCEPTION"] == (
        ["AssertionError"] if code else []
    )


@pytest.mark.skipif(sys.version_info < (3, 14), reason="PEP 649 deferred annotations")
def test_recording_preserves_deferred_annotations(tmp_path):
    target = tmp_path / "deferred.py"
    target.write_text(
        "def annotation():\n"
        "    raise RuntimeError('annotation evaluated during recording')\n"
        "def withdraw(balance: annotation()):\n"
        "    balance -= 20\n"
        "    return balance\n"
        "assert withdraw(100) == 80\n",
        encoding="utf-8",
    )
    run, rows = record(tmp_path, target)
    assert run.returncode == 0, run.stderr
    assert not any(row.get("function") == "annotation" for row in rows)
    assert [
        row["locals"]["balance"]["value"]
        for row in rows
        if row.get("function") == "withdraw" and row["phase"] == "before_line"
    ] == [100, 80]


def test_divide(tmp_path):
    run, rows = record(tmp_path, EXAMPLES / "exception/divide.py")
    assert run.returncode == 1 and "ZeroDivisionError" in run.stderr
    inner, outer = [r for r in rows if r["event_type"] == "EXCEPTION"]
    assert inner["locals"]["denominator"]["value"] == 0
    assert outer["traceback"] == [["divide.py", outer["line"]], ["divide.py", inner["line"]]]
    assert inner["parent_frame_id"] == outer["frame_id"]


@pytest.mark.parametrize("module", [True, False])
def test_launch(tmp_path, module):
    folder = tmp_path / "pkg"
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "helper.py").write_text("value=17")
    script = folder / "main.py"
    script.write_text(
        ("from .helper import value" if module else "from helper import value")
        + """
import sys, os
print(sys.argv[1:], os.getcwd()==sys.argv[-1], __name__)
print('target-stderr',file=sys.stderr)
raise SystemExit(value)
"""
    )
    args = ["--module", "pkg.main"] if module else [script]
    run, rows = record(tmp_path, *args, "--", "--max-events", "hello world", str(tmp_path))
    assert run.returncode == 17, run.stderr
    assert run.stdout == f"{['--max-events', 'hello world', str(tmp_path)]} True __main__\n"
    assert "target-stderr" in run.stderr
    assert any(r.get("source", "").endswith("helper.py") for r in rows)


def test_recursive_caught_and_private(tmp_path):
    (tmp_path / "pyforix.toml").write_text('[privacy]\nexclude_variables=["customer_id"]')
    (tmp_path / "main.py").write_text("""
def recurse(n):
    customerId="CANARY"
    Password="CANARY"
    record={"api-KEY":"CANARY"}
    if n:
        return recurse(n-1)
    try:
        raise ValueError("CANARY")
    except ValueError:
        return 42
assert recurse(2)==42
""")
    run, rows = record(tmp_path, "main.py")
    assert run.returncode == 0 and rows[-1]["outcome"] == "completed"
    assert any(r.get("exception_type") == "ValueError" for r in rows)
    calls = [r for r in rows if r["event_type"] == "CALL"]
    assert len({r["frame_id"] for r in calls}) == 4
    assert [r["parent_frame_id"] for r in calls[1:]] == [r["frame_id"] for r in calls[:-1]]


def test_mutation_and_deletion(tmp_path):
    (tmp_path / "app.py").write_text("a=[]\nb=a\na.append(1)\ndel b\na=None\n")
    run, rows = record(tmp_path, "app.py")
    assert run.returncode == 0
    before, after, deleted, null = [r["locals"] for r in rows[-5:-1]]
    assert before["a"]["items"] == []
    assert after["a"]["items"] == [{"type": "int", "value": 1}]
    assert after["b"]["object_ref"] == after["a"]["object_ref"]
    with reader(next(tmp_path.rglob("recording.sqlite3")).parent) as db:
        assert [
            r[0]
            for r in db.execute(
                "SELECT operation FROM variable_changes WHERE variable_name='b' ORDER BY seq"
            )
        ] == ["create", "update", "delete"]
    assert "b" not in deleted
    assert null["a"] == {"type": "null"}


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ("max_events=2", "event_limit"),
        ("max_event_bytes=512", "event_bytes_limit"),
    ],
)
def test_limits_do_not_stop_target(tmp_path, config, reason):
    (tmp_path / "pyforix.toml").write_text("[recording]\n" + config)
    (tmp_path / "app.py").write_text("x='a'*500\nfor i in range(10):\n    print(i)\n")
    run, rows = record(tmp_path, "app.py")
    assert run.returncode == 0 and run.stdout.endswith("9\n")
    assert rows[-1]["reason"] == reason
    if reason == "event_limit":
        assert len(rows) == 3


def test_below_sqlite_minimum(tmp_path):
    (tmp_path / "pyforix.toml").write_text("[recording]\nmax_session_bytes=1024")
    (tmp_path / "app.py").write_text("print('finished')")
    run = subprocess.run(
        [sys.executable, "-m", "pyforix", "record", "app.py"],
        cwd=tmp_path,
        env={**os.environ, "PYFORIX_HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    assert run.stdout == "finished\n"
    manifest = next(tmp_path.rglob("manifest.json"))
    assert json.loads(manifest.read_bytes())["reason"] == "session_bytes_limit"
    assert sum(p.stat().st_size for p in manifest.parent.iterdir()) <= 1024


def test_filters_and_suspension(tmp_path):
    (tmp_path / "pyforix.toml").write_text(
        '[recording]\nfunctions=["gen"]\nexclude_paths=["helper.py"]'
    )
    (tmp_path / "helper.py").write_text("def gen(): return 'CANARY'\ngen()")
    (tmp_path / "app.py").write_text("import helper\ndef gen(): yield 1\nassert list(gen())==[1]")
    run, rows = record(tmp_path, "app.py")
    assert run.returncode == 0 and len(rows) > 1
    assert all(
        r["capture_status"] == "unsupported_suspension" and r["source"] == "app.py"
        for r in rows[:-1]
    )


def test_source_saved_at_capture(tmp_path):
    (tmp_path / "pyforix.toml").write_text("[recording]\ncapture_source=true")
    app = tmp_path / "app.py"
    app.write_text("password='CANARY'\ncount=12\n")
    run, _ = record(tmp_path, "app.py")
    assert run.returncode == 0
    app.write_text("count=53")
    with reader(next(tmp_path.rglob("recording.sqlite3")).parent) as db:
        source = db.execute("SELECT * FROM sources").fetchone()
        assert source["content_text"] == "# omitted\ncount=12\n"
        assert source["capture_status"] == "sanitized" and len(source["content_hash"]) == 64
