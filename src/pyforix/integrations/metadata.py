"""Explicit build labels and active OpenTelemetry context, never baggage."""

import os
import re
import sys


def labels() -> dict[str, str]:
    result = {}
    project = os.getenv("PYFORIX_PROJECT", "")
    if re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._+-]{0,63}", project):
        result["project"] = project
    release = os.getenv("PYFORIX_RELEASE", "")
    if re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z._+-]{0,63}", release):
        result["release"] = release
    commit = os.getenv("PYFORIX_COMMIT", "")
    if re.fullmatch("[a-fA-F0-9]{7,64}", commit):
        result["commit"] = commit.lower()
    trace = sys.modules.get("opentelemetry.trace")
    if trace is not None and os.getenv("PYFORIX_OTEL") == "1":
        try:
            ctx = trace.get_current_span().get_span_context()
            if ctx.is_valid:
                result.update(trace_id=f"{ctx.trace_id:032x}", span_id=f"{ctx.span_id:016x}")
        except Exception:  # noqa: BLE001 - a third-party span provider may fail
            return result
    return result
