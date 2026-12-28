import tracemalloc
from pathlib import Path

import pytest

from pyforix import Recorder, invariant
from pyforix.analysis.profiling import metrics
from pyforix.query.executor import query
from pyforix.storage.catalog import folder_for


def transaction(balance):
    note = None
    password = "private"
    balance -= 20
    return balance, note, password


@invariant(name="nonnegative")
def rule(balance):
    return balance >= 0


@invariant(name="invalid")
def broken():
    raise ValueError("sensitive")


def test_real_metrics(tmp_path, monkeypatch):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    prior = tracemalloc.is_tracing()
    with Recorder(root=Path(__file__).parent, memory=True, sample_interval=1) as rec:
        value, _, _ = transaction(10)
        assert rec.check(rule, value) is False
        assert rec.check(broken) is None
    assert tracemalloc.is_tracing() == prior
    folder = folder_for(rec.session_id)
    result = metrics(folder)
    assert [f["result"] for f in result["findings"]] == ["violation", "evaluation_error"]
    assert result["frames"][0]["inclusive_ns"] > 0
    assert result["peaks"]["sampled_rss_bytes"] == max(s["rss_bytes"] for s in result["samples"])
    assert result["samples"][0]["rss_bytes"] > 0
    assert [s["seq"] for s in metrics(folder, 2, 3)["samples"]] == [2, 3]
    assert (
        query(folder, 'FIND EVENTS WHERE variable = "balance" AND value < 0 LIMIT 2')[0][
            "scalar_number"
        ]
        == -10
    )
    assert query(folder, 'FIND FIRST CHANGE WHERE variable = "note" AND value IS NULL')
    assert query(folder, 'FIND EVENTS WHERE variable = "password" AND value IS UNKNOWN')
    for bad in [
        "DROP TABLE sessions",
        "FIND EVENTS WHERE value = 1; SELECT 2",
        "FIND CALLS WHERE line = 1 LIMIT 90000",
        '__import__("os")',
    ]:
        with pytest.raises(ValueError):
            query(folder, bad)


def process_payment(amount):
    user = {"email": "first"}
    user["email"] = None
    return amount, user


def test_query_forms(tmp_path, monkeypatch):
    from pyforix.query.executor import query_page

    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent, functions=["process_payment"]) as rec:
        for amount in (0, -1, 2):
            process_payment(amount)
    folder = folder_for(rec.session_id)
    calls = query(
        folder, 'FIND CALLS WHERE function = "process_payment" AND argument.amount <= 0 LIMIT 50'
    )
    assert [r["scalar_number"] for r in calls] == [0, -1]
    assert len(query(folder, 'FIND CALLS WHERE function = "process_payment"')) == 3
    sql = "FIND FUNCTIONS WHERE duration_ms >= 0 ORDER BY duration_ms DESC LIMIT 2"
    page = query_page(folder, sql)
    rest = query_page(folder, sql, page["next_cursor"])
    assert rest["next_cursor"] is None
    records = page["items"] + rest["items"]
    assert len({r["frame_id"] for r in records}) == 3
    durations = [r["duration_ms"] for r in records]
    assert durations == sorted(durations, reverse=True)
    hit = query(folder, 'FIND FIRST CHANGE WHERE variable = "user.email" AND value IS NULL')
    assert len(hit) == 1 and hit[0]["type_tag"] == "null"
    assert not query(folder, 'FIND EVENTS WHERE variable = "user.missing" AND value IS NULL')
    assert query(folder, 'FIND EVENTS WHERE variable = "user.missing" AND value IS UNKNOWN')
    for invalid in (
        "FIND EVENTS WHERE argument.amount = 1",
        'FIND EVENTS WHERE variable = "user.__class__()"',
        "FIND FUNCTIONS WHERE duration_ms < 1e999",
        'FIND CALLS WHERE function = "x" ORDER BY duration_ms DESC',
    ):
        with pytest.raises(ValueError):
            query(folder, invalid)


def allocate_for_test():
    return bytearray(64000)


def test_external_profiler_and_sites(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    owns = not tracemalloc.is_tracing()
    if owns:
        tracemalloc.start()
    try:
        with Recorder(
            root=Path(__file__).parent, functions=["allocate_for_test"], memory=True
        ) as rec:
            kept = allocate_for_test()
        assert tracemalloc.is_tracing() and len(kept) == 64000
        result = metrics(folder_for(rec.session_id))
        assert result["gc"]["snapshot_status"] == "sampled"
        assert result["gc"]["collections"] >= 0
        assert any(s["net_bytes"] >= 64000 for s in result["allocation_sites"])
        assert all(s["relative_path"] == "test_metrics.py" for s in result["allocation_sites"])
    finally:
        if owns:
            tracemalloc.stop()


def test_growth_and_plateau():
    from pyforix.analysis.profiling import trend

    growing = trend(list(enumerate([5000, 6000, 7000, 8000, 9000, 10000])))
    flat = trend(list(enumerate([5000, 6000, 7000, 8000, 8000, 8000])))
    assert growing["sustained_growth"] and not growing["flat_tail"]
    assert flat["flat_tail"] and not flat["sustained_growth"]
    assert flat["delta_bytes"] == 3000


def test_public_sdk_and_comparison(tmp_path, monkeypatch):
    from pyforix import trace
    from pyforix.analysis.comparison import compare
    from pyforix.storage.catalog import sessions

    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    monkeypatch.chdir(Path(__file__).parent)

    @trace
    def multiply(n):
        return 2 * n

    assert multiply(2) == 4
    assert len(sessions()) == 1
    ids = []
    for _ in range(2):
        with Recorder(capture_variables=True, memory_profiling=True, sample_interval=1) as rec:
            assert multiply(2) == 4
        ids.append(rec.session_id)
    assert len(sessions()) == 3
    diff = compare(*map(folder_for, ids))
    assert diff["memory_peaks"]["candidate"]["python_peak_bytes"] > 0
    assert diff["timing_changes"][0]["function"] == "multiply"


def test_caught_exception_trigger(tmp_path, monkeypatch):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))

    def caught():
        try:
            return 1 / 0
        except ZeroDivisionError:
            return 42

    with Recorder(
        root=Path(__file__).parent, flight_events=20, flight_exceptions=["ZeroDivisionError"]
    ) as rec:
        assert caught() == 42
    assert rec.reason == "exception_trigger_limit"
    from pyforix.analysis.exceptions import analyze

    assert analyze(folder_for(rec.session_id))[0]["exception"] == "ZeroDivisionError"
