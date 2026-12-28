import json

from hypothesis import given
from hypothesis import strategies as st

from pyforix.config import RecordingConfig
from pyforix.recording.serializer import Snapshot


@given(st.lists(st.integers(-1000, 1000), max_size=40))
def test_observed_list_is_independent(values):
    expected = values.copy()
    raw, status = Snapshot(RecordingConfig()).capture({"a": values, "b": values})
    values.append(None)
    saved = json.loads(raw)
    assert status == "complete"
    assert [v["value"] for v in saved["a"]["items"]] == expected
    assert saved["b"] == {"type": "ref", "object_ref": saved["a"]["object_ref"]}


@given(
    st.recursive(
        st.none() | st.text() | st.floats() | st.binary(), lambda s: st.lists(s, max_size=8)
    ),
    st.integers(128, 2048),
)
def test_bound(value, budget):
    raw, status = Snapshot(RecordingConfig(max_frame_bytes=budget)).capture({"v": value})
    assert len(raw) <= budget and isinstance(json.loads(raw), dict)
    assert status in {"complete", "partial", "frame_limit"}
