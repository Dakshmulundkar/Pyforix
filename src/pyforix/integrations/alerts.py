"""Explicit local failure notifications. Destinations come only from host code."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock, Thread
from time import monotonic

from pyforix.storage.catalog import folder_for, summary


@dataclass(frozen=True)
class Alert:
    reason: str
    fingerprint: str | None

    def payload(self) -> bytes:
        return json.dumps(
            {"product": "pyforix", "reason": self.reason, "fingerprint": self.fingerprint}
        ).encode()


def webhook(url: str) -> Callable[[Alert], None]:
    raise ValueError("HTTPS delivery was removed in 0.1.3. Pass a local callback to Alerts.")


class Alerts:
    """One in-flight delivery per policy. Coalesce bursts without an unbounded queue."""

    def __init__(self, notify: Callable[[Alert], None], *, cooldown: int = 60, slow_ms: int = 0):
        if not 0 <= cooldown <= 86400 or not 0 <= slow_ms <= 86400000:
            raise ValueError("Invalid alert threshold")
        self.notify = notify
        self.cooldown = cooldown
        self.slow_ms = slow_ms
        self.lock = Lock()
        self.until: dict[str, float] = {}
        self.worker: Thread | None = None
        self.dropped = 0
        self.errors = 0

    def submit(self, session_id: str, failed: bool, elapsed_ms: float) -> None:
        if not failed and (not self.slow_ms or elapsed_ms < self.slow_ms):
            return
        issue = summary(folder_for(session_id), include_source=True).get("issue")
        alert = Alert("failure" if failed else "latency", issue["fingerprint"] if issue else None)

        def send() -> None:
            try:
                self.notify(alert)
            except Exception:  # noqa: BLE001 - user callback errors must stay private
                self.errors += 1

        with self.lock:
            now = monotonic()
            if (self.worker and self.worker.is_alive()) or now < self.until.get(alert.reason, 0):
                self.dropped += 1
                return
            self.until[alert.reason] = now + self.cooldown
            self.worker = Thread(target=send, daemon=True, name="pyforix-alert")
            self.worker.start()
