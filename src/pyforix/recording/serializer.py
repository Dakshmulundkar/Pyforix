"""Freeze only exact builtins. Never dispatch through a target object's protocols."""

import json
import math
import sys
from itertools import chain, islice
from typing import Any

from pyforix.config import RecordingConfig
from pyforix.security.redaction import sensitive

type Value = dict[str, Any]


_ENCODER = json.JSONEncoder(allow_nan=False, separators=(",", ":"))


def encode(data: object) -> bytes:
    return _ENCODER.encode(data).encode("ascii")


class Snapshot:
    def __init__(self, cfg: RecordingConfig):
        self.cfg = cfg
        self._name_policy: dict[str, bool] = {}
        self.refs: dict[int, str] = {}
        self._active: list[object] = []
        self.scope_complete = True
        self.truncated = False
        self.partial = False
        self.remaining = cfg.max_frame_bytes

    def _sensitive_binding(self, name: str) -> bool:
        # The immutable capture policy is scoped to one recorder. Never cache values or dict keys.
        if name not in self._name_policy:
            result = sensitive(name, self.cfg.exclude_variables)
            if len(self._name_policy) < 512:
                self._name_policy[name] = result
            return result
        return self._name_policy[name]

    def unknown(self, reason: str, tag: str = "truncated") -> Value:
        self.partial = True
        self.truncated |= tag == "truncated"
        return {"type": tag, "reason": reason}

    def freeze(self, x: Any) -> Value:
        """Freeze one standalone graph, without sharing IDs with other observations."""
        try:
            return self._freeze(x, 0)
        finally:
            self._reset()

    def _reset(self) -> None:
        self._active.clear()
        self.refs.clear()
        self.remaining = self.cfg.max_frame_bytes
        self.partial = False

    def _freeze(self, x: Any, depth: int) -> Value:
        self.remaining -= 24
        if self.remaining < 0:
            return self.unknown("frame_limit")
        if x is sys.argv or x is sys.orig_argv:
            return self.unknown("secret_policy", "redacted")
        kind = type(x)
        if x is None:
            return {"type": "null"}
        if kind is bool:
            return {"type": "bool", "value": x}
        if kind is int:
            if x.bit_length() > 2048:
                return self.unknown("integer_limit")
            self.remaining -= x.bit_length() // 3
            return {"type": "int", "value": x}
        if kind is float:
            return {"type": "float", "value": x if math.isfinite(x) else str(x)}
        if kind is str:
            if (
                len(x) > self.cfg.max_string_bytes
                or len(x.encode("utf8", "surrogatepass")) > self.cfg.max_string_bytes
            ):
                return self.unknown("string_limit")
            self.remaining -= len(encode(x))
            return {"type": "str", "value": x}
        if kind is bytes:
            return self.unknown("bytes_omitted", "opaque")
        if not any(kind is t for t in (dict, list, tuple, set, frozenset)):
            return self.unknown("unsupported_type", "opaque")
        if id(x) in self.refs:
            return {"type": "ref", "object_ref": self.refs[id(x)]}
        if depth >= self.cfg.max_object_depth:
            return self.unknown("depth_limit")
        ref = f"o{len(self.refs) + 1}"
        self._active.append(x)  # Prevent ID reuse during this traversal only.
        self.refs[id(x)] = ref
        items: list[Any] = []
        count = len(x)
        values = x.items() if kind is dict else x
        for entry in islice(values, self.cfg.max_collection_items):
            if self.remaining <= 0:
                break
            if kind is dict:
                key, value = entry
                # Unknown key types cannot be checked against the privacy policy.
                if type(key) is str and sensitive(key, self.cfg.exclude_variables):
                    pair = [self.unknown("secret_policy", "redacted")] * 2
                elif any(type(key) is t for t in (str, int, bool, float, type(None))):
                    pair = [self._freeze(key, depth + 1), self._freeze(value, depth + 1)]
                else:
                    pair = [self.unknown("unverified_key", "opaque")] * 2
                items.append(pair)
            else:
                items.append(self._freeze(entry, depth + 1))
        if kind is set or kind is frozenset:
            items.sort(key=encode)
        truncated = len(items) != count or count != len(x)
        self.truncated |= truncated
        self.partial |= truncated
        return {"type": kind.__name__, "object_ref": ref, "items": items, "truncated": truncated}

    def capture(
        self, bindings: Any, global_scope: dict[str, Any] | None = None
    ) -> tuple[bytes, str]:
        self.truncated = False
        self.scope_complete = False
        result: Value = {}
        if not self.cfg.capture_locals and not self.cfg.capture_globals:
            return b"{}", "disabled"
        try:
            complete = True
            local_items = bindings.items() if self.cfg.capture_locals else ()
            include_global = (
                self.cfg.capture_globals
                and type(global_scope) is dict
                and (bindings is not global_scope or not self.cfg.capture_locals)
            )
            other_items = (
                global_scope.items() if include_global and global_scope is not None else ()
            )
            combined = chain(
                ((False, k, v) for k, v in local_items), ((True, k, v) for k, v in other_items)
            )
            for index, (is_global, name, value) in enumerate(combined):
                if index >= self.cfg.max_collection_items or self.remaining <= 0:
                    complete = False
                    self.partial = True
                    break
                if type(name) is not str or len(name) > 256:
                    complete = False
                    self.partial = True
                    continue
                # Pytest assertion rewriting can temporarily duplicate a sensitive operand.
                if (
                    name.startswith(("@py_", "@pytest"))
                    or name.startswith("__")
                    and name.endswith("__")
                ):
                    continue
                label = "global:" + name if is_global else name
                if label in result or len(label) > 256:
                    complete = False
                    self.partial = True
                    continue
                result[label] = (
                    self.unknown("secret_policy", "redacted")
                    if self._sensitive_binding(name)
                    else self._freeze(value, 0)
                )
            raw = encode(result)
            if len(raw) > self.cfg.max_frame_bytes:
                self.truncated = True
                return b"{}", "frame_limit"
            self.scope_complete = complete
            self.truncated |= not complete
            return raw, "partial" if self.partial else "complete"
        except Exception:  # noqa: BLE001 - discard the snapshot without exposing target details
            return b"{}", "capture_error"
        finally:
            self._reset()
