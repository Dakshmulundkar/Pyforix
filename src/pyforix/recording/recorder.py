"""Producer side of the bounded handoff."""

from dataclasses import fields
from pathlib import Path
from queue import Full
from time import perf_counter_ns

from pyforix.analysis.profiling import Sampler
from pyforix.config import RecordingConfig
from pyforix.models import Event, Observation
from pyforix.recording.serializer import encode
from pyforix.recording.writer import Writer

# All Event fields are immutable, so the size check needs no deep copy.
_HEADERS = tuple(f.name for f in fields(Event) if f.name != "locals_json")


def fits(event: Event, limit: int) -> bool:
    """Avoid temporary JSON when the worst possible header fits comfortably."""
    room = limit - len(event.locals_json)
    if room < 0:
        return False
    if not event.traceback and not event.source_text and room >= 1024:
        # ASCII JSON needs at most two six-byte escapes per Unicode code point.
        # Reserve 1024 bytes for keys, punctuation, literals and three line numbers.
        chars = (
            len(event.event_type)
            + len(event.phase)
            + len(event.frame_id)
            + len(event.parent_frame_id or "")
            + len(event.source)
            + len(event.function)
            + len(event.capture_status)
            + len(event.exception_type or "")
            + len(event.source_status)
            + len(event.thread_id)
            + len(event.task_id or "")
        )
        if 1024 + 12 * chars <= room and all(
            n is None or n.bit_length() <= 64
            for n in (event.line, event.previous_observed_line, event.first_line)
        ):
            return True
    return len(encode({key: getattr(event, key) for key in _HEADERS})) <= room


class Recorder:
    def __init__(self, folder: Path, cfg: RecordingConfig, target: str):
        self.sampler = Sampler() if cfg.memory else None
        self.writer = Writer(folder, cfg, target)
        self.cfg = cfg
        self.reason: str | None = None
        self.writer.thread.start()
        self.writer.ready.wait()
        self.start = perf_counter_ns()

    def active(self) -> bool:
        if self.writer.failure:
            self.reason = self.writer.failure
        elif self.writer.accepted >= self.cfg.max_events:
            self.reason = "event_limit"
        elif perf_counter_ns() - self.start >= self.cfg.max_seconds * 10**9:
            self.reason = "duration_limit"
        return self.reason is None

    def enqueue(self, item: Observation | None) -> bool:
        writer = self.writer
        while not writer.failure and writer.thread.is_alive():
            try:
                if item is not None and writer.pending.full():
                    writer.pressure += 1
                writer.pending.put(item, timeout=0.05)
                if item is not None:
                    writer.peak = max(writer.peak, 1, writer.pending.qsize())
                return True
            except Full:
                continue
        self.reason = writer.failure or "writer_error"
        return False

    def observe(self, event: Event) -> None:
        if not self.active():
            return
        if not fits(event, self.cfg.max_event_bytes):
            self.reason = "event_bytes_limit"
            return
        seq = self.writer.accepted + 1
        sample = (
            self.sampler.sample()
            if self.sampler
            and (
                seq == 1
                or seq % self.cfg.sample_interval == 0
                or event.event_type == "RETURN"
                and not event.parent_frame_id
            )
            else None
        )
        item = Observation(seq, perf_counter_ns() - self.start, event, sample)
        if self.enqueue(item):
            self.writer.accepted = item.seq

    def finish(self, outcome: str, exit_code: int | None) -> None:
        writer = self.writer
        if self.sampler:
            writer.profile = self.sampler.close()
        writer.outcome = outcome
        writer.exit_code = exit_code
        writer.reason = self.reason
        writer.elapsed = perf_counter_ns() - self.start
        writer.finished.set()
        self.enqueue(None)
        writer.thread.join()
        self.reason = writer.failure or self.reason
