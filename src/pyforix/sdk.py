"""Headless synchronous recording in the calling interpreter."""

import inspect
import sys
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Self, overload

from pyforix.config import RecordingConfig, load_config
from pyforix.instrumentation.tracer import Tracer
from pyforix.recording.recorder import Recorder as Sink
from pyforix.storage.catalog import new_folder


class Recorder:
    def __init__(
        self,
        *,
        root: Path | str | None = None,
        config: RecordingConfig | None = None,
        _directory: Path | None = None,
        **options: Any,
    ):
        self.reports: list[tuple[Any, ...]] = []
        self._directory = _directory
        self.root = Path(root or Path.cwd()).resolve()
        for alias, field in (
            ("capture_variables", "capture_locals"),
            ("memory_profiling", "memory"),
        ):
            if alias in options:
                if field in options:
                    raise ValueError(f"Specify only one of {alias} and {field}")
                options[field] = options.pop(alias)
        if "include" in options:
            options["include_paths"] = options.pop("include")
        if config and options:
            raise ValueError("use either config or explicit options")
        self.config = config or load_config(Path("pyforix.toml"), **options)
        self.session_id: str | None = None
        self.tracer: Tracer | None = None
        self.reason: str | None = None
        self.failed = False

    def __enter__(self) -> Self:
        if self.session_id or sys.gettrace() is not None or sys.getprofile() is not None:
            raise RuntimeError("nested, reused or conflicting recorder")
        folder = new_folder(self._directory)
        self.session_id = folder.name
        print(
            f"PyForix recording {self.session_id}. Review sensitive locals before sharing.",
            file=sys.stderr,
        )
        sink = Sink(folder, self.config, "sdk")
        if sink.writer.failure:
            sink.finish("interrupted", None)
            raise RuntimeError("unable to start recorder")
        self.tracer = Tracer(self.root, sink)
        try:
            self.tracer.start()
        except BaseException:
            sink.finish("interrupted", None)
            raise
        return self

    def trigger(self) -> None:
        """Freeze the current flight window, leaving target execution untouched."""
        if not self.tracer or not self.config.flight_events:
            raise RuntimeError("flight recorder inactive")
        self.tracer.sink.reason = "trigger_limit"

    def check[**P](self, fn: Callable[P, bool], *args: P.args, **kwargs: P.kwargs) -> bool | None:
        if not self.tracer:
            raise RuntimeError("no active recording")
        name = fn.__dict__.get("__pyforix_invariant__")
        if not name:
            raise ValueError("register predicate with @invariant")
        sink = self.tracer.sink
        if len(sink.writer.findings) >= 1000:
            raise ValueError("invariant check limit")
        try:
            result = fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 - predicate failures are data, never target failures
            result = None
        status = (
            "passed" if result is True else "violation" if result is False else "evaluation_error"
        )
        if result is False and self.config.flight_events:
            self.trigger()
        sink.writer.findings.append((sink.writer.accepted or None, name, status))
        return result if type(result) is bool else None

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        if self.tracer is None:
            raise RuntimeError("recorder inactive")
        tracer, self.tracer = self.tracer, None
        tracer.stop()
        tracer.sink.writer.reports = tuple(self.reports)
        tracer.sink.finish("failed" if kind or self.failed else "completed", None)
        self.reason = tracer.sink.reason
        return False


@overload
def trace[**P, T](target: Callable[P, T], /, **options: Any) -> Callable[P, T]: ...


@overload
def trace[**P, T](**options: Any) -> Callable[[Callable[P, T]], Callable[P, T]]: ...


def trace[**P, T](target: Callable[P, T] | None = None, /, **options: Any) -> Any:
    def decorate(fn: Callable[P, T]) -> Callable[P, T]:
        if (
            inspect.isgeneratorfunction(fn)
            or inspect.iscoroutinefunction(fn)
            or inspect.isasyncgenfunction(fn)
        ):
            raise TypeError("only synchronous functions supported")

        @wraps(fn)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
            if isinstance(sys.gettrace(), Tracer):
                return fn(*args, **kwargs)
            with Recorder(**options):
                return fn(*args, **kwargs)

        return wrapped

    return decorate(target) if target is not None else decorate
