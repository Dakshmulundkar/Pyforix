"""Producer side of the bounded handoff."""

from dataclasses import asdict
from pathlib import Path
from queue import Full
from time import perf_counter_ns

from pyforix.analysis.profiling import Sampler
from pyforix.config import RecordingConfig
from pyforix.models import Event, Observation
from pyforix.recording.serializer import encode
from pyforix.recording.writer import Writer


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
        fields = asdict(event)
        raw = fields.pop("locals_json")
        if len(raw) + len(encode(fields)) > self.cfg.max_event_bytes:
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
