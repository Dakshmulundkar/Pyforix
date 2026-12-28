import subprocess
import sys
from pathlib import Path

from pyforix.analysis.comparison import compare
from pyforix.analysis.exceptions import analyze
from pyforix.storage.catalog import folder_for, sessions


def test_cross_revision(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2] / "examples"
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))

    def capture(name, code):
        target = tmp_path / "program.py"
        target.write_text((root / name).read_text() if name else code)
        run = subprocess.run(
            [sys.executable, "-m", "pyforix", "record", target],
            cwd=tmp_path,
            check=False,
            capture_output=True,
        )
        assert run.returncode in (0, 1)
        return folder_for(sessions()[0]["id"])

    base = capture("regression/baseline.py", "")
    other = capture("regression/candidate.py", "")
    diff = compare(base, other)
    assert diff["candidate_divergence"]["variable"] == "rate"
    assert diff["candidate_divergence"]["baseline"]["scalar_number"] == 0.18
    assert diff["candidate_divergence"]["candidate"]["scalar_number"] == 0.28
    incompatible = capture(
        None, (root / "regression/candidate.py").read_text().replace("total(100)", "total(110)")
    )
    assert compare(base, incompatible)["comparability"] == "incompatible"
    fixed = capture("banking/fixed.py", "")
    buggy = capture("banking/buggy.py", "")
    assert compare(fixed, buggy)["candidate_divergence"]["variable"] == "balance"
    assert compare(fixed, buggy)["timing_changes"]
    finding = next(c for f in analyze(buggy) for c in f["candidates"] if c["name"] == "balance")
    assert "duplicate deduction" in finding["reason"]
    assert len(finding["observations"]) == 3
    (tmp_path / "pyforix.toml").write_text("[recording]\ncapture_source=true")
    source = """def calculate(amount):
    unrelated=3
    rate=0.18
    tax=rate*amount
    return tax
assert calculate(100)==18
"""
    before = capture(None, source)
    after = capture(None, source.replace("3", "4").replace("0.18", "0.28"))
    ranked = compare(before, after)
    assert ranked["first_observed"]["variable"] == "unrelated"
    assert ranked["candidate_divergence"]["variable"] == "rate"
    assert ranked["candidate_divergence"]["expression_match"]
    assert ranked["confidence"] == "medium"
    division = capture("exception/divide.py", "")
    assert any(c["name"] == "denominator" for f in analyze(division) for c in f["candidates"])


def test_operands(tmp_path, monkeypatch):
    from pyforix import Recorder

    def check_operators():
        numerator = 0
        divisor = 0
        items = [1]
        index = 4
        table = {1: True}
        missing = 7
        receiver = None
        try:
            return numerator / divisor
        except ZeroDivisionError:
            pass
        try:
            return items[index]
        except IndexError:
            pass
        try:
            return table[missing]
        except KeyError:
            pass
        try:
            return receiver.value
        except AttributeError:
            pass
        try:
            assert items == []
        except AssertionError:
            pass
        try:
            return items + index
        except TypeError:
            pass

    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(
        root=Path(__file__).parent, capture_source=True, functions=["check_operators"]
    ) as rec:
        check_operators()
    rows = analyze(folder_for(rec.session_id))
    names = {r["exception"]: {c["name"] for c in r["candidates"]} for r in rows}
    assert names == {
        "ZeroDivisionError": {"divisor"},
        "IndexError": {"index"},
        "KeyError": {"missing"},
        "AttributeError": {"receiver"},
        "AssertionError": {"items"},
        "TypeError": {"items", "index"},
    }
    for row in rows:
        assert all(c["last_change"] <= row["seq"] and c["reason"] for c in row["candidates"])


def test_structure_and_private_values(tmp_path, monkeypatch):
    import json

    from pyforix import Recorder

    def extra():
        return 5

    def target(items):
        items.append("CANARY")
        if len(items) > 1:
            extra()

    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    sessions = []
    for values in ([], ["CANARY"]):
        with Recorder(
            root=Path(__file__).parent, functions=["target", "extra"], capture_source=True
        ) as rec:
            target(values)
        sessions.append(folder_for(rec.session_id))
    result = compare(*sessions)
    assert (
        result["comparability"] == "incompatible" and "observed argument" in result["incompatible"]
    )
    assert any(d["variable"] == "items" for d in result["differences"])
    assert any(
        d["candidate"]["function"] == "extra"
        for d in result["structural_differences"]
        if d["candidate"]
    )
    assert "CANARY" not in json.dumps(result)
