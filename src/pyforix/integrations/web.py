"""Opt-in request flight recording with no web framework dependency."""

import asyncio
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from random import random
from time import monotonic
from typing import Any

from pyforix.config import RecordingConfig
from pyforix.integrations.alerts import Alerts
from pyforix.sdk import Recorder
from pyforix.storage.catalog import delete


@dataclass
class Response:
    status: int = 200


class Monitor:
    def __init__(
        self,
        root: Path | str,
        *,
        sample_rate: float = 0.01,
        window: int = 500,
        max_events: int = 5000,
        max_seconds: int = 10,
        keep_success: bool = False,
        exceptions: tuple[str, ...] = (),
        alerts: Alerts | None = None,
    ):
        if not 0 <= sample_rate <= 1 or not 1 <= window <= max_events:
            raise ValueError("Invalid sample rate or event window")
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("Expected application directory")
        self.rate = sample_rate
        self.keep = keep_success
        self.alerts = alerts
        self.errors = 0
        self.skipped = 0
        self.config = RecordingConfig(
            mode="lightweight",
            capture_locals=False,
            flight_events=window,
            flight_exceptions=exceptions,
            max_events=max_events,
            max_seconds=max_seconds,
            queue_capacity=64,
            max_session_bytes=16 << 20,
        )

    @contextmanager
    def request(self, *, asynchronous: bool = False) -> Iterator[Response]:
        response = Response()
        if random() >= self.rate or sys.gettrace() is not None or sys.getprofile() is not None:
            self.skipped += 1
            yield response
            return
        try:
            rec = Recorder(root=self.root, config=self.config)
            rec.__enter__()
        except Exception:  # noqa: BLE001 - never suppress a request on recorder startup failure
            self.errors += 1
            yield response
            return
        start = monotonic()
        raised = True
        try:
            if asynchronous and rec.tracer:
                rec.tracer.request_task = asyncio.current_task()
            yield response
            raised = False
        finally:
            elapsed = (monotonic() - start) * 1000
            try:
                rec.failed = raised or response.status >= 500
                rec.__exit__(None, None, None)
                triggered = rec.reason == "exception_trigger_limit"
                if rec.session_id:
                    if self.alerts:
                        self.alerts.submit(rec.session_id, rec.failed or triggered, elapsed)
                    if not self.keep and not rec.failed and not triggered:
                        delete(rec.session_id)
            except Exception:  # noqa: BLE001 - fail open on recorder errors
                # Recorder failures must not replace application errors or responses.
                self.errors += 1

    def fastapi(self, app: Any) -> Any:
        async def asgi(scope: dict[str, Any], receive: Any, send: Any) -> None:
            if scope["type"] != "http":
                await app(scope, receive, send)
                return
            with self.request(asynchronous=True) as response:

                async def forward(message: dict[str, Any]) -> None:
                    if message["type"] == "http.response.start":
                        response.status = message["status"]
                    await send(message)

                await app(scope, receive, forward)

        return asgi

    def flask(self, app: Any) -> Any:
        def wsgi(environ: dict[str, Any], start_response: Any) -> Any:
            with self.request() as response:

                def forward(status: str, *args: Any, **kwargs: Any) -> Any:
                    response.status = int(status[:3])
                    return start_response(status, *args, **kwargs)

                return app(environ, forward)

        return wsgi

    def django(self, get_response: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def middleware(request: Any) -> Any:
            with self.request() as response:
                result = get_response(request)
                response.status = result.status_code
                return result

        return middleware
