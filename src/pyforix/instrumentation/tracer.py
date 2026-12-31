import asyncio
import inspect
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from types import FrameType, TracebackType
from typing import Any

from pyforix.instrumentation.concurrency import Lanes
from pyforix.instrumentation.filters import source_path
from pyforix.instrumentation.sources import capture
from pyforix.models import Event
from pyforix.recording.recorder import Recorder
from pyforix.recording.serializer import Snapshot

PHASES = {
    "call": "call_entry",
    "line": "before_line",
    "return": "return_observed",
    "exception": "exception_observed",
}
SUSPENDABLE = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR


@dataclass(slots=True)
class Activation:
    uid: str
    parent: str | None
    source: str
    previous: int | None = None


class Tracer:
    def __init__(self, root: Path, sink: Recorder):
        self.root = root
        self.sink = sink
        self.cfg = sink.cfg
        self.frames: dict[int, Activation] = {}
        self.count = 0
        self.lanes = Lanes() if self.cfg.threads or self.cfg.tasks else None
        self.lock = threading.RLock()
        self.closed = False
        self.request_task: asyncio.Task[Any] | None = None
        self.excluded: set[str] = set()
        self.snapshot = Snapshot(self.cfg)

    def start(self) -> None:
        if sys.gettrace() is not None or sys.getprofile() is not None:
            raise RuntimeError("PyForix requires an unused trace and profile hook")
        if self.cfg.threads:
            if threading.gettrace() is not None:
                raise RuntimeError("thread trace already set")
            threading.settrace(self)
        sys.settrace(self)

    def stop(self) -> None:
        if sys.gettrace() is self:
            sys.settrace(None)
        else:
            self.sink.reason = "trace_hook_changed"
        with self.lock:
            self.closed = True
            if self.cfg.threads and threading.gettrace() is self:
                threading.settrace(None)
            self.frames.clear()

    def traceback(self, tb: TracebackType | None) -> tuple[tuple[str, int], ...]:
        result = []
        for _ in range(16):
            if tb is None:
                break
            name = source_path(tb.tb_frame.f_code.co_filename, self.root, self.cfg)
            if name:
                result.append((name, tb.tb_lineno))
            tb = tb.tb_next
        return tuple(result)

    def __call__(self, frame: FrameType, event: str, arg: Any) -> "Tracer|None":
        with self.lock:
            if self.closed:
                # threading.settrace only resets the default for future workers.
                if sys.gettrace() is self:
                    sys.settrace(None)
                if frame.f_trace is self:
                    frame.f_trace = None
                return None
            return self.observe(frame, event, arg)

    def observe(self, frame: FrameType, event: str, arg: Any) -> "Tracer|None":
        try:
            if self.request_task is not None and asyncio.current_task() is not self.request_task:
                return None
            if self.sink.reason or event not in PHASES:
                return None
            if self.cfg.mode == "lightweight" and event == "line":
                return self
            key = id(frame)
            code = frame.f_code
            if event == "call":
                if self.cfg.functions and code.co_name not in self.cfg.functions:
                    return None
                filename = code.co_filename
                if filename in self.excluded:
                    return None
                path = source_path(filename, self.root, self.cfg)
                if path is None:
                    # Only cache rejections. Recheck accepted paths for redirected links.
                    if (
                        len(self.excluded) < 4096
                        and len(filename) <= 1024
                        and Path(filename).is_absolute()
                    ):
                        self.excluded.add(filename)
                    return None
                if self.cfg.mode == "lightweight" and not code.co_flags & SUSPENDABLE:
                    frame.f_trace_lines = False
                sampler = self.sink.sampler
                if sampler and len(sampler.paths) < 1024:
                    sampler.paths[filename] = path
                parent = self.frames.get(id(frame.f_back))
                self.count += 1
                self.frames[key] = Activation(
                    f"f{self.count}", parent.uid if parent else None, path
                )
            if not self.sink.active():
                return None
            state = self.frames[key]
            exc = None
            trace: tuple[tuple[str, int], ...] = ()
            if event == "exception":
                name = arg[0].__name__ if type(arg[0]) is type else None
                exc = name[:128] if type(name) is str else "unknown"
                trace = self.traceback(arg[2])
            truncated = False
            scope_complete = False
            if code.co_flags & SUSPENDABLE:
                raw, status = b"{}", "unsupported_suspension"
            elif (
                not (self.cfg.capture_locals or self.cfg.capture_globals)
                or self.cfg.mode == "lightweight"
            ):
                raw, status = b"{}", "disabled"
            else:
                bindings = frame.f_locals
                # Class bodies may expose arbitrary metaclass-provided mappings.
                if type(bindings) is dict or (
                    sys.version_info >= (3, 13) and code.co_flags & inspect.CO_OPTIMIZED
                ):
                    snapshot = self.snapshot
                    raw, status = snapshot.capture(
                        bindings, frame.f_globals if self.cfg.capture_globals else None
                    )
                    scope_complete = snapshot.scope_complete
                    truncated = snapshot.truncated
                else:
                    raw, status = b"{}", "unsupported_scope"
            text, source_status = (
                capture(self.root, state.source, self.cfg) if event == "call" else (None, "omitted")
            )
            self.sink.observe(
                Event(
                    event.upper(),
                    PHASES[event],
                    state.uid,
                    state.parent,
                    state.source,
                    code.co_name[:256],
                    frame.f_lineno,
                    state.previous,
                    status,
                    exc,
                    trace,
                    raw,
                    text,
                    source_status,
                    code.co_firstlineno,
                    scope_complete,
                    truncated,
                    self.lanes.thread() if self.lanes else "t1",
                    self.lanes.task() if self.lanes and self.cfg.tasks else None,
                )
            )
            if (
                self.cfg.flight_events
                and exc
                and exc in self.cfg.flight_exceptions
                and not self.sink.reason
            ):
                self.sink.reason = "exception_trigger_limit"
            state.previous = frame.f_lineno
            if event == "return":
                del self.frames[key]
                return None
            return self
        except Exception:  # noqa: BLE001 - a callback failure must never escape into target code
            self.sink.reason = "observation_error"
            self.frames.clear()
            return None
