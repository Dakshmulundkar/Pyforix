"""Plan age and count retention over closed local sessions only."""

from datetime import UTC, datetime, timedelta
from typing import Any

from pyforix.storage.catalog import delete, sessions


def prune(
    *, days: int | None = None, keep: int | None = None, apply: bool = False
) -> list[dict[str, Any]]:
    if days is None and keep is None:
        raise ValueError("Set days or keep")
    if (days is not None and not 1 <= days <= 36500) or (keep is not None and keep < 1):
        raise ValueError("Retention limits must be positive")
    cutoff = datetime.now(UTC) - timedelta(days=days or 0)
    result = []
    closed = [s for s in sessions() if s["status"] != "recording" and s["ended_at"]]
    for index, row in enumerate(closed):
        old = days is not None and datetime.fromisoformat(row["ended_at"]) < cutoff
        excess = keep is not None and index >= keep
        if not (old or excess):
            continue
        result.append(
            {
                "id": row["id"],
                "ended_at": row["ended_at"],
                "reason": "age" if old else "count",
                "deleted": apply,
            }
        )
        if apply:
            delete(row["id"])
    return result
