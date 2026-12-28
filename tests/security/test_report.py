import json
from pathlib import Path

from pyforix import Recorder
from pyforix.reporting.reports import generate
from pyforix.storage.catalog import folder_for


def target(amount):
    password = "CANARY"
    note = "<script>CANARY</script>"
    return amount * 2, password, note


def test_report(tmp_path, monkeypatch):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent) as rec:
        target(9137355)
    folder = folder_for(rec.session_id)
    output = tmp_path / "evidence"
    result = generate(folder, folder, output)
    assert result["comparison"]["difference_count_bounded"] == 0
    assert json.loads((output / "report.json").read_bytes())["candidate"]["id"] == rec.session_id
    for path in output.iterdir():
        raw = path.read_bytes()
        assert b"CANARY" not in raw and b"<script>" not in raw and b"9137355" not in raw
