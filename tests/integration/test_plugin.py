import subprocess
import sys

import pytest

from pyforix.storage.database import reader


@pytest.mark.parametrize("failures_only", [True, False])
def test_plugin_preserves_results(tmp_path, failures_only):
    (tmp_path / "pyforix.toml").write_text("[recording]\ncapture_source=true")
    (tmp_path / "test_example.py").write_text("""
import pytest

@pytest.fixture
def before():
    raise ValueError("setup")

@pytest.fixture
def after():
    yield 1
    raise ValueError("end")

def test_ok(): pass

def test_failure():
    amount=4
    password="CANARY_TEST_VALUE"
    assert amount==5, password

def test_setup(before): pass

def test_teardown(after): pass

@pytest.mark.skip
def test_skip(): pass

@pytest.mark.xfail
def test_x(): assert False
""")
    out = tmp_path / "data"
    cmd = [sys.executable, "-m", "pytest", "-q"]
    original = subprocess.run(cmd, cwd=tmp_path, capture_output=True, check=False)
    result = subprocess.run(
        [
            *cmd,
            "--pyforix",
            "--pyforix-output",
            str(out),
            *(["--pyforix-failures-only"] if failures_only else []),
        ],
        cwd=tmp_path,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == original.returncode == 1, result.stderr
    files = list(out.rglob("recording.sqlite3"))
    assert len(files) == (3 if failures_only else 6), result.stdout
    phases = set()
    for file in files:
        assert b"CANARY_TEST_VALUE" not in file.read_bytes()
        with reader(file.parent) as db:
            from pyforix.analysis.comparison import tests

            for phase in tests(db):
                if phase["exception_type"] == "AssertionError" and phase["outcome"] == "failed":
                    assert phase["evidence"]["traceback"]
                    assert "assertion" not in phase["evidence"]  # sensitive identifier on that line
            phases.update(tuple(r) for r in db.execute("SELECT phase,outcome FROM tests"))
            if db.execute(
                "SELECT 1 FROM tests WHERE exception_type='AssertionError' AND outcome='failed'"
            ).fetchone():
                assert db.execute(
                    "SELECT 1 FROM variable_changes WHERE variable_name='amount'"
                ).fetchone()
    assert {("setup", "failed"), ("teardown", "failed"), ("call", "failed")} <= phases
    if not failures_only:
        assert ("call", "xfail") in phases and ("setup", "skipped") in phases


def test_ci_reports_verified_phases(tmp_path):
    import json
    import os
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    test = tmp_path / "test_example.py"
    test.write_text(
        "import pytest\n@pytest.mark.parametrize('x',[1],ids=['CANARY'])\ndef test_input(x): assert x==1\n"
    )
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "pyforix.integrations.pytest_plugin",
        "--pyforix",
        "--pyforix-output",
    ]
    good = tmp_path / "baseline"
    bad = tmp_path / "candidate"
    subprocess.run([*cmd, str(good)], cwd=tmp_path, capture_output=True, check=True, timeout=60)
    test.write_text(test.read_text().replace("x==1", "x==2"))
    assert (
        subprocess.run(
            [*cmd, str(bad)], cwd=tmp_path, capture_output=True, check=False, timeout=60
        ).returncode
        == 1
    )
    output = tmp_path / "evidence"
    report = [
        sys.executable,
        str(root / "scripts/ci_report.py"),
        "--output",
        str(output),
        "--baseline",
        str(good),
        "--revision",
        "a" * 40,
        "--good-revision",
        "b" * 40,
    ]
    subgroup = {**os.environ, "PYFORIX_HOME": str(bad)}
    subprocess.run(report, cwd=tmp_path, env=subgroup, check=True)
    data = json.loads((output / "report.json").read_bytes())
    assert "unverified test identity" in data["comparison"]["incompatible"]
    assert data["revisions"]["candidate"] == "a" * 40
    assert not any(b"CANARY" in p.read_bytes() for p in tmp_path.rglob("recording.sqlite3"))
    report[5] = str(bad)
    failed = subprocess.run(report, cwd=tmp_path, env=subgroup, capture_output=True, check=False)
    assert failed.returncode and b"Baseline must have passed" in failed.stderr
