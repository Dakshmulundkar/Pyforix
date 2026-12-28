"""Independent whole-frame oracle, including identity links and nonfinite floats."""

import json
import sqlite3
from contextlib import closing

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pyforix.config import RecordingConfig
from pyforix.models import Event, Observation
from pyforix.recording.checkpoints import History
from pyforix.recording.serializer import Snapshot
from pyforix.storage.database import migrate
from pyforix.storage.repository import StateUnavailable, state_at


@given(
    st.integers(1, 12),
    st.lists(
        st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=8), st.floats()),
        min_size=3,
        max_size=35,
    ),
    st.integers(2, 12),
)
@settings(max_examples=50, deadline=None)
def test_whole_snapshots_match_every_available_sequence(interval, values, gap):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA foreign_keys=ON")
        migrate(db)
        db.row_factory = sqlite3.Row
        history = History(interval)
        cycle = []
        cycle.append(cycle)
        bindings = {"graph": cycle, "alias": cycle}
        expected = []
        for n, value in enumerate(values, 1):
            if n % 3:
                bindings["current"] = value
            else:
                bindings.pop("current", None)
            cycle[1:] = [value]
            raw, status = Snapshot(RecordingConfig()).capture(bindings)
            if n == gap:
                raw, status = b"{}", "capture_error"
            expected.append(raw)
            event = Event(
                "CALL" if n == 1 else "LINE",
                "call_entry" if n == 1 else "before_line",
                "f1",
                None,
                "main.py",
                "main",
                n,
                n - 1,
                status,
                None,
                (),
                raw,
                scope_complete=n != gap,
            )
            history.append(db, Observation(n, n, event))
        for n, raw in enumerate(expected, 1):
            if n == gap:
                with pytest.raises(StateUnavailable):
                    state_at(db, n)
            else:
                frame = state_at(db, n)["f1"]
                assert frame["line"] == n
                assert json.dumps(frame["locals"], sort_keys=True) == json.dumps(
                    json.loads(raw), sort_keys=True
                )
