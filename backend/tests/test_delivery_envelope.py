"""Failure responses must not become an alternative content delivery path."""

from fastapi.testclient import TestClient


def test_unexpected_error_is_generic_and_not_cacheable(pilot, monkeypatch):
    def fail():
        raise RuntimeError("EDITOR_ONLY_FAILURE_SENTINEL")

    monkeypatch.setattr(pilot.app.state.workflow, "cards", fail)
    client = TestClient(pilot.app, raise_server_exceptions=False)
    try:
        response = client.post("/api/login", json={"username": "journalist", "password": "journalist-demo"})
        assert response.status_code == 200
        response = client.get("/api/journalist/cards")
        assert response.status_code == 500
        assert response.headers["cache-control"] == "no-store"
        assert "EDITOR_ONLY" not in response.text
        assert "RuntimeError" not in response.text
        assert set(response.json()) == {"detail"}
    finally:
        client.close()
