from pathlib import Path

from fastapi.testclient import TestClient

from pyforix import Recorder
from pyforix.api.main import MAX_BYTES, create_app


def sample():
    value = 1
    return value + 1


def test_auth_and_trace(monkeypatch, tmp_path):
    monkeypatch.setenv("PYFORIX_HOME", str(tmp_path))
    with Recorder(root=Path(__file__).parent, functions=["sample"]) as rec:
        sample()
    origin = "http://127.0.0.1:8000"
    with TestClient(create_app(8000, "launch"), base_url=origin) as client:
        url = "/api/v1/sessions"
        assert client.get(url).status_code == 401
        assert client.get("/api/v1/issues").status_code == 401
        headers = {"origin": origin, "x-pyforix": "1", "x-ticket": "launch"}
        for name in headers:
            duplicate = [*headers.items(), (name, "untrusted")]
            assert client.post("/api/v1/bootstrap", headers=duplicate).status_code == 403
        assert client.post("/api/v1/bootstrap", headers=headers).status_code == 204
        assert client.post("/api/v1/bootstrap", headers=headers).status_code == 403
        assert client.get(url, headers={"host": "malicious"}).status_code == 403
        assert client.get(url, headers={"origin": "https://malicious"}).status_code == 403
        assert client.get(url + "?limit=9999").status_code == 422
        listing = client.get(url).json()["items"][0]
        assert listing["id"] == rec.session_id
        assert listing["first_source"] == "test_api.py"
        base = url + "/" + rec.session_id
        assert client.get(url + "?search=does-not-match").json()["items"] == []
        assert client.get(url + "?search=test_api.py").json()["items"][0]["id"] == rec.session_id
        assert client.get(base + "/origins?frame=f1&name=value&seq=3").json()[0]["name"] == "value"
        condition = {"condition": 'variable = "value" AND value = 1', "seq": 0}
        assert client.post(base + "/breakpoint", json=condition).status_code == 403
        assert (
            client.post(base + "/breakpoint", headers=headers, json=condition).json()["items"][0][
                "seq"
            ]
            == 3
        )
        assert (
            client.post(
                base + "/breakpoint", headers=headers, json={"condition": "eval(1)", "seq": 0}
            ).status_code
            == 422
        )
        assert client.get(base + "/events?limit=2").json()["next_cursor"] == 2
        seek = client.get(base + "/events?from_seq=2&limit=1").json()
        assert seek["items"][0]["seq"] == 2 and seek["next_cursor"] == 1
        assert client.get(base + "/events?from_seq=2&cursor=1").json()["items"][0]["seq"] == 3
        assert client.get(base + "/events?from_seq=0").status_code == 422
        assert client.get(url + "?status=failed").json()["items"] == []
        detail = client.get(base).json()
        assert detail["source_count"] == 1
        assert detail["last_observation_seq"] == detail["last_committed_seq"] - 1
        assert client.get(base + "/variables?search=missing").json()["items"] == []
        assert (
            client.get(base + "/variables/history?frame_id=f1&name=value&from_seq=4").json()[
                "items"
            ]
            == []
        )
        assert client.get(base + "/events?task_id=unknown").json()["items"] == []
        assert client.get(base + "/events?test=unknown").json()["items"] == []
        assert client.get(base + "/threads?thread_id=unknown").json()["frames"] == []
        assert client.get(base + "/call-graph?max_nodes=0").status_code == 422
        assert client.get(base + "/events/1").json()["event_type"] == "CALL"
        assert client.get(base + "/events?limit=1").json()["items"][0]["checkpoint"] == 1
        assert (
            client.get(base + "/state?seq=3").json()["frames"]["f1"]["locals"]["value"]["value"]
            == 1
        )
        assert client.get(base + "/state?seq=500").status_code == 409
        for suffix in [
            "",
            "/exceptions",
            "/variables",
            "/variables/history?frame_id=f1&name=value",
            "/sources/1",
            "/events/1",
        ]:
            assert client.get(base + suffix).status_code == 200
        for endpoint in ("call-graph", "threads", "memory", "metrics", "findings", "tests"):
            assert client.get(base + "/" + endpoint).status_code == 200
        assert (
            client.patch(base, json={"display_name": "renamed"}, headers=headers).json()[
                "display_name"
            ]
            == "renamed"
        )
        assert (
            client.patch(
                base, json={"display_name": "x", "path": "../"}, headers=headers
            ).status_code
            == 422
        )
        response = client.post(
            base + "/query",
            headers=headers,
            json={"expression": "FIND EVENTS WHERE line > 0 LIMIT 1"},
        )
        assert response.json()["next_cursor"] == 1
        bad = client.post(
            base + "/query", headers=headers, json={"expression": "FIND EVENTS WHERE line = ;"}
        )
        assert bad.status_code == 422 and "column" in bad.json()["error"]["message"]
        assert client.delete(base + "?confirm=true").status_code == 403
        assert (
            client.post(
                "/api/v1/imports", headers=headers, content=b"z" * (MAX_BYTES + 1)
            ).status_code
            == 413
        )
        assert client.post("/api/v1/imports", headers=headers, content=b"junk").status_code == 422
        data = client.get(base + "/export").content
        assert client.post("/api/v1/imports", headers=headers, content=data).status_code == 200
        assert client.delete(base + "?confirm=true", headers=headers).status_code == 200


def test_demo_denies_local_service(monkeypatch):
    import pytest

    monkeypatch.setenv("PYFORIX_PROFILE", "demo")
    with pytest.raises(RuntimeError):
        create_app(8000, "test")
