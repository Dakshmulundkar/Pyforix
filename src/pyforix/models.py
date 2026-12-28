from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Event:
    event_type: str
    phase: str
    frame_id: str
    parent_frame_id: str | None
    source: str
    function: str
    line: int | None
    previous_observed_line: int | None
    capture_status: str
    exception_type: str | None
    traceback: tuple[tuple[str, int], ...]
    locals_json: bytes
    source_text: str | None = None
    source_status: str = "omitted"
    first_line: int | None = None
    scope_complete: bool = True
    truncated: bool = False
    thread_id: str = "t1"
    task_id: str | None = None


@dataclass(frozen=True, slots=True)
class Observation:
    seq: int
    elapsed_ns: int
    event: Event
    memory: tuple[int | None, int, int] | None = None
