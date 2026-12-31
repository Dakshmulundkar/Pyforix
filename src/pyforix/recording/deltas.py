"""Frame observations are independent frozen graphs. Never compare live locals."""

import json
import math
from dataclasses import dataclass, field
from typing import Any

from pyforix.models import Event
from pyforix.recording.serializer import encode

type State = dict[str, dict[str, Any]]
type Change = tuple[str, str, str | None, float | int | None, str]


def projection(name: str, operation: str, value: dict[str, Any]) -> Change:
    tag = value["type"]
    scalar = value.get("value")
    number = None
    if (
        type(scalar) is int
        and abs(scalar) <= 2**53
        or type(scalar) is float
        and math.isfinite(scalar)
    ):
        number = scalar
    quality = tag if tag in ("opaque", "redacted", "truncated", "ref") else "known"
    if value.get("truncated"):
        quality = "truncated"
    return name, operation, tag, number, quality


@dataclass
class Timeline:
    frames: State = field(default_factory=dict)
    retire: str | None = None
    sizes: dict[str, int] = field(default_factory=dict)
    total: int = 0

    def advance(self, e: Event, source_id: int) -> tuple[dict[str, Any], list[Change]]:
        """Include the returning frame at N. Remove it immediately before N+1."""
        if self.retire:
            del self.frames[self.retire]
            self.total -= self.sizes.pop(self.retire)
        previous = self.frames.get(e.frame_id)
        if (previous is None) != (e.event_type == "CALL"):
            raise ValueError("invalid frame lifetime")
        old = previous["locals"] if previous else {}
        current = json.loads(e.locals_json)
        updates = {}
        changes = []
        for name, value in current.items():
            # Scalar tags disambiguate int/bool. Keep byte comparison for signed zero,
            # graph ordering and nested containers.
            if (
                name in old
                and value["type"] in ("int", "bool", "null", "str")
                and value == old[name]
            ):
                continue
            if name not in old or encode(value) != encode(old[name]):
                op = "update" if name in old else "create"
                if name not in old and previous and not previous["scope_complete"]:
                    op = "observed"
                updates[name] = value
                changes.append(projection(name, op, value))
        # A reference tag can remain unchanged while its owning binding changes.
        changed_refs = {
            v["object_ref"] for v in updates.values() if "object_ref" in v and v["type"] != "ref"
        }
        if changed_refs:
            for name, value in current.items():
                if (
                    name not in updates
                    and value["type"] == "ref"
                    and value["object_ref"] in changed_refs
                ):
                    changes.append(projection(name, "update", value))
        removed = sorted(old.keys() - current.keys())
        for name in removed:
            changes.append(
                (
                    name,
                    "delete" if e.scope_complete else "unobserved",
                    None,
                    None,
                    "absent" if e.scope_complete else "unknown",
                )
            )
        meta = {
            "parent": e.parent_frame_id,
            "source_id": source_id,
            "function": e.function,
            "line": e.line,
            "quality": e.capture_status,
            "scope_complete": e.scope_complete,
            "thread_id": e.thread_id,
            "task_id": e.task_id,
            "returning": e.event_type == "RETURN",
        }
        self.frames[e.frame_id] = {**meta, "locals": current}
        size = len(e.locals_json) + len(encode(meta))
        self.total += size - self.sizes.get(e.frame_id, 0)
        self.sizes[e.frame_id] = size
        if self.total > 4 * 1024 * 1024 or len(self.frames) > 2048:
            raise OverflowError("active state limit")
        delta = {
            "frame": e.frame_id,
            "retire": self.retire,
            "enter": previous is None,
            # Version 2 inherits unchanged frame metadata from the last observation.
            "patch": meta
            if previous is None
            else {k: v for k, v in meta.items() if previous[k] != v},
            "set": updates,
            "remove": removed,
        }
        self.retire = e.frame_id if e.event_type == "RETURN" else None
        return delta, changes


def apply(state: State, delta: dict[str, Any]) -> None:
    if delta["retire"]:
        del state[delta["retire"]]
    fid = delta["frame"]
    if delta["enter"] != (fid not in state):
        raise ValueError("invalid activation")
    bindings = {} if delta["enter"] else state[fid]["locals"]
    for name in delta["remove"]:
        del bindings[name]
    bindings.update(delta["set"])
    if "patch" in delta:
        if delta["enter"]:
            state[fid] = {**delta["patch"], "locals": bindings}
        else:
            state[fid].update(delta["patch"])
    else:
        state[fid] = {**delta["meta"], "locals": bindings}
