"""Enable explicitly with -p pyforix.integrations.pytest_plugin --pyforix."""

import sqlite3
import tempfile
import warnings
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from pyforix.sdk import Recorder
from pyforix.security.redaction import sensitive
from pyforix.storage.catalog import session_root

ACTIVE = pytest.StashKey[Recorder]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("pyforix")
    group.addoption("--pyforix", action="store_true", help="record selected tests")
    group.addoption("--pyforix-failures-only", action="store_true", help="retain failed tests only")
    group.addoption("--pyforix-mode", choices=["standard", "lightweight", "deep"])
    group.addoption("--pyforix-output", type=Path, help="output home directory")


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("pyforix") and (
        getattr(config, "workerinput", None) or config.getoption("numprocesses", default=None)
    ):
        raise pytest.UsageError("PyForix requires serial pytest")


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, Any, Any]:
    cfg = item.config
    if not cfg.getoption("pyforix"):
        return (yield)
    out = cfg.getoption("pyforix_output")
    stage: tempfile.TemporaryDirectory[str] | None = None
    try:
        dest = out.resolve() / "sessions" if out else session_root()
        if dest.resolve() != dest:
            raise ValueError("redirected directory")
        dest.mkdir(parents=True, exist_ok=True, mode=0o700)
        stage = tempfile.TemporaryDirectory(dir=dest.parent)
        rec = Recorder(
            root=cfg.rootpath, mode=cfg.getoption("pyforix_mode"), _directory=Path(stage.name)
        )
        rec.__enter__()
    except (OSError, ValueError, RuntimeError, TypeError, ImportError):
        if stage is not None:
            stage.cleanup()
        warnings.warn("PyForix recording unavailable", stacklevel=2)
        return (yield)
    item.stash[ACTIVE] = rec
    try:
        return (yield)
    finally:
        del item.stash[ACTIVE]
        failed = any(row[3] == "failed" for row in rec.reports)
        try:
            rec.__exit__(AssertionError if failed else None, None, None)
            if rec.session_id and (failed or not cfg.getoption("pyforix_failures_only")):
                (Path(stage.name) / rec.session_id).rename(dest / rec.session_id)
        except (sqlite3.Error, OSError, RuntimeError):
            warnings.warn("PyForix could not finalize recording", stacklevel=2)
        finally:
            stage.cleanup()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[Any]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    rec = item.stash.get(ACTIVE, None)
    if rec and rec.tracer:
        sink = rec.tracer.sink
        end = sink.writer.accepted
        start = rec.reports[-1][5] + 1 if rec.reports else 1
        node = item.nodeid
        # Parameter IDs may contain arbitrary values even when the test name is innocuous.
        prefix, bracket, _ = node.partition("[")
        node = "[redacted]" if sensitive(prefix, ()) else prefix + ("[redacted]" if bracket else "")
        attempt = 1 + sum(r[2] == report.when for r in rec.reports)
        outcome = str(report.outcome)
        if hasattr(report, "wasxfail"):
            outcome = "xfail" if report.skipped else "xpass"
        exc = (
            call.excinfo.type.__name__ if call.excinfo and type(call.excinfo.type) is type else None
        )
        if report.failed and rec.config.flight_events and not sink.reason:
            rec.trigger()
        rec.reports.append(
            (node, attempt, report.when, outcome, start, end, int(report.duration * 1e9), exc)
        )
    return report
