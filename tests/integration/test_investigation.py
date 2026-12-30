import asyncio
import sys
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from pyforix import Recorder
from pyforix.analysis.comparison import compare
from pyforix.analysis.exceptions import analyze
from pyforix.analysis.investigate import groups, lineage
from pyforix.cli.main import app
from pyforix.integrations.alerts import Alert, Alerts, webhook
from pyforix.integrations.web import Monitor
from pyforix.query.executor import QueryError, query_page
from pyforix.storage.catalog import folder_for, search_sessions, sessions
from pyforix.storage.database import reader
from pyforix.storage.retention import prune

ROOT = Path(__file__).parent


def example():
    units = 2
    price = 4
    subtotal = price * units
    total = subtotal - 8
    return 10 / total


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))


def test_evidence(monkeypatch):
    monkeypatch.setenv("PYFORIX_RELEASE", "v012")
    monkeypatch.setenv("PYFORIX_COMMIT", "123456789abc")
    for _ in range(2):
        with pytest.raises(ZeroDivisionError), Recorder(root=ROOT, capture_source=True) as rec:
            example()
    folder = folder_for(rec.session_id)
    cause = analyze(folder)[0]
    assert "divisor" in cause["likely_cause"]
    nodes = lineage(folder, cause["frame_id"], "total", cause["seq"])
    assert [node["name"] for node in nodes] == ["total", "subtotal", "price", "units"]
    assert nodes[0]["inputs"] == ["subtotal"]
    assert len(search_sessions("v012")) == 2
    assert len(search_sessions("123456789abc")) == 2
    group = groups(search_sessions("ZeroDivisionError"))[0]
    assert len(group["sessions"]) == 2
    assert len(search_sessions(group["fingerprint"])) == 2
    condition = 'FIND EVENTS WHERE variable = "total" AND value = 0'
    hit = query_page(folder, condition, pivot=0)["items"][0]["seq"]
    assert hit == nodes[0]["seq"]
    assert query_page(folder, condition, pivot=hit)["items"] == []
    assert query_page(folder, condition, pivot=hit + 1, reverse=True)["items"][0]["seq"] == hit
    with pytest.raises(QueryError):
        query_page(folder, "FIND EVENTS WHERE value = eval(0)", pivot=0)
    runner = CliRunner()
    assert runner.invoke(app, ["sessions", "search", "--grouped"]).exit_code == 0
    assert runner.invoke(app, ["sessions", "prune", "--keep", "1"]).exit_code == 0
    assert len(sessions()) == 2
    with Recorder(root=ROOT) as active:
        assert all(row["id"] != active.session_id for row in prune(keep=1, apply=True))
    assert len(sessions()) == 2
    with pytest.raises(ValueError):
        prune(apply=True)


def test_request_capture():
    alerts = []
    policy = Alerts(alerts.append, cooldown=60)
    monitor = Monitor(ROOT, sample_rate=1, alerts=policy)
    with monitor.request():
        pass
    assert not sessions()
    for _ in range(2):
        with pytest.raises(ZeroDivisionError), monitor.request():
            example()
    assert len(sessions()) == 2 and sessions()[0]["mode"] == "lightweight"
    policy.worker.join(2)
    assert len(alerts) == 1 and alerts[0].fingerprint and policy.dropped == 1
    assert monitor.errors == 0 and sys.gettrace() is None
    with (
        Monitor(ROOT, sample_rate=1, exceptions=("ZeroDivisionError",)).request(),
        pytest.raises(ZeroDivisionError),
    ):
        example()
    assert sessions()[0]["reason"] == "exception_trigger_limit"
    with Monitor(ROOT, sample_rate=0).request() as response:
        response.status = 503
    assert len(sessions()) == 3


def test_webhook():
    with pytest.raises(ValueError):
        webhook("http://example.invalid")
    with patch("pyforix.integrations.alerts.HTTPSConnection") as connect:
        client = connect.return_value
        client.getresponse.return_value.status = 302
        with pytest.raises(RuntimeError):
            webhook("https://example.invalid/notify")(Alert("failure", None))
        assert client.request.call_count == 1
        assert client.request.call_args.kwargs["body"] == Alert("failure", None).payload()
        client.close.assert_called_once()


def test_retention_clock_and_latency():
    alerts = []
    policy = Alerts(alerts.append, slow_ms=50)
    with Recorder(root=ROOT) as rec:
        pass
    policy.submit(rec.session_id, False, 20)
    assert not alerts
    policy.submit(rec.session_id, False, 55)
    policy.worker.join(2)
    assert alerts[0].reason == "latency"
    assert not prune(days=3)
    with patch("pyforix.storage.retention.datetime", wraps=datetime) as clock:
        clock.now.return_value = datetime.now(UTC) + timedelta(days=4)
        assert prune(days=3)[0]["id"] == rec.session_id
    assert len(sessions()) == 1


def test_concurrent_asgi_isolation():
    monitor = Monitor(ROOT, sample_rate=1, keep_success=True)

    async def unrelated():
        return 42

    async def handler():
        return await asyncio.create_task(unrelated())

    async def run():
        with monitor.request(asynchronous=True):
            assert await handler() == 42

    asyncio.run(run())
    with reader(folder_for(sessions()[0]["id"])) as db:
        names = {row[0] for row in db.execute("SELECT function_name FROM frames")}
    assert "handler" in names and "unrelated" not in names


def test_timing_regression():
    def measured():
        return 1

    paths = []
    for delay in (100_000, 5_000_000):
        with (
            patch("pyforix.recording.recorder.perf_counter_ns", count(0, delay).__next__),
            Recorder(root=ROOT, functions=["measured"]) as rec,
        ):
            measured()
        paths.append(folder_for(rec.session_id))
    assert compare(*paths)["performance_regressions"][0]["function"] == "measured"
    assert not compare(*paths[::-1])["performance_regressions"]
