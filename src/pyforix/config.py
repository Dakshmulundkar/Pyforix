import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class RecordingConfig:
    mode: str = "standard"
    capture_locals: bool = True
    capture_globals: bool = False
    checkpoint_interval: int = 100
    queue_capacity: int = 512
    capture_source: bool = False
    memory: bool = False
    threads: bool = False
    tasks: bool = False
    flight_events: int = 0
    flight_exceptions: tuple[str, ...] = ()
    flight_bytes: int = 0
    flight_seconds: int = 0
    sample_interval: int = 100
    max_events: int = 100_000
    max_session_bytes: int = 256 << 20
    max_seconds: int = 3600
    max_object_depth: int = 4
    max_collection_items: int = 50
    max_string_bytes: int = 512
    max_frame_bytes: int = 16384
    max_event_bytes: int = 32768
    include_paths: tuple[str, ...] = ("*",)
    exclude_paths: tuple[str, ...] = ()
    functions: tuple[str, ...] = ()
    exclude_variables: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (self.flight_bytes or self.flight_seconds) and not self.flight_events:
            raise ValueError("rolling limits require flight_events")
        if self.mode not in ("standard", "lightweight", "deep"):
            raise ValueError("unsupported mode")
        if type(self.threads) is not bool or type(self.tasks) is not bool:
            raise ValueError("concurrency")
        limits = {
            "flight_events": (0, 100000),
            "flight_bytes": (0, 2**30),
            "flight_seconds": (0, 86400),
            "sample_interval": (1, 10000),
            "checkpoint_interval": (1, 10000),
            "queue_capacity": (1, 2048),
            "max_events": (1, 1_000_000),
            "max_session_bytes": (1024, 2**30),
            "max_seconds": (1, 86400),
            "max_object_depth": (0, 10),
            "max_collection_items": (1, 500),
            "max_string_bytes": (1, 8192),
            "max_frame_bytes": (128, 65536),
            "max_event_bytes": (512, 131072),
        }
        for key, (low, high) in limits.items():
            n = getattr(self, key)
            if type(n) is not int or not low <= n <= high:
                raise ValueError(key)
        if (
            type(self.capture_globals) is not bool
            or type(self.memory) is not bool
            or type(self.capture_source) is not bool
            or type(self.capture_locals) is not bool
        ):
            raise ValueError("capture_locals")
        for patterns in (
            self.include_paths,
            self.exclude_paths,
            self.flight_exceptions,
            self.functions,
            self.exclude_variables,
        ):
            if (
                type(patterns) is not tuple
                or len(patterns) > 100
                or any(type(p) is not str or not 0 < len(p) <= 256 for p in patterns)
            ):
                raise ValueError("patterns")


def settings(path: Path) -> dict[str, Any]:
    data = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    storage = data.get("storage", {})
    server = data.get("server", {})
    if (
        type(storage) is not dict
        or storage.keys() - {"home"}
        or type(server) is not dict
        or server.keys() - {"host", "port"}
    ):
        raise ValueError("unsupported storage or server option")
    port = server.get("port", 8000)
    if (
        server.get("host", "127.0.0.1") != "127.0.0.1"
        or type(port) is not int
        or not 1024 <= port <= 65535
    ):
        raise ValueError("invalid loopback host or port")
    if "home" in storage and (
        type(storage["home"]) is not str
        or not Path(storage["home"]).is_absolute()
        or storage["home"].startswith(("//", "\\\\"))
    ):
        raise ValueError("use an absolute local storage folder")
    return data


def load_config(path: Path, max_events: int | None = None, **overrides: Any) -> RecordingConfig:
    data = settings(path)
    options: dict[str, Any] = data.get("recording", {})
    privacy = data.get("privacy", {})
    if (
        data.keys() - {"recording", "privacy", "storage", "server"}
        or type(options) is not dict
        or type(privacy) is not dict
        or privacy.keys() - {"exclude_variables", "redact_secrets", "index_text_values"}
        or privacy.pop("redact_secrets", True) is not True
        or privacy.pop("index_text_values", False) is not False
    ):
        raise ValueError("unsupported configuration")
    if options.keys() - {f.name for f in fields(RecordingConfig)}:
        raise ValueError("unknown option")
    options.update(privacy)
    if "PYFORIX_MODE" in os.environ:
        options["mode"] = os.environ["PYFORIX_MODE"]
    if "PYFORIX_MAX_EVENTS" in os.environ:
        options["max_events"] = int(os.environ["PYFORIX_MAX_EVENTS"])
    options.update({key: value for key, value in overrides.items() if value is not None})
    if options.get("mode") == "deep":
        options.setdefault("max_object_depth", 8)
        options.setdefault("max_frame_bytes", 32768)
        options.setdefault("max_event_bytes", 65536)
    elif options.get("mode") == "lightweight":
        options["capture_locals"] = False
        options["capture_globals"] = False
    if max_events is not None:
        options["max_events"] = max_events
    validated: dict[str, Any] = {k: tuple(v) if type(v) is list else v for k, v in options.items()}
    return RecordingConfig(**validated)
