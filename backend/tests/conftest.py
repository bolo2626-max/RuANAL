"""Isolated API clients for the synthetic editorial pilot.

No live collector, source account or production database is used by these tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any

import pytest
from fastapi.testclient import TestClient


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@dataclass
class ApiSession:
    client: TestClient
    csrf_token: str

    def request(self, method: str, url: str, **kwargs: Any):
        headers = dict(kwargs.pop("headers", {}))
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers.setdefault("X-CSRF-Token", self.csrf_token)
        return self.client.request(method, url, headers=headers, **kwargs)


@dataclass
class Pilot:
    app: Any
    settings: Any
    editor: ApiSession
    journalist: ApiSession


def login(client: TestClient, username: str) -> ApiSession:
    response = client.post("/api/login", json={
        "username": username,
        "password": f"{username}-demo",
    })
    assert response.status_code == 200, response.text
    session = response.json()
    assert session["user"]["role"] == username
    assert session["csrf_token"]
    return ApiSession(client, session["csrf_token"])


@pytest.fixture
def pilot(tmp_path: Path):
    # Import inside the fixture so test collection does not construct an app or
    # touch configured storage. create_app owns the startup lifecycle.
    from app.config import Settings
    from app.main import create_app

    media_ru = tmp_path / "media_ru"
    media_ua = tmp_path / "media_ua"
    for folder in (media_ru, media_ua):
        folder.mkdir()
        (folder / "restricted-fixture.txt").write_text(
            "EDITOR_ONLY_MEDIA_SENTINEL", encoding="utf-8"
        )
    settings = Settings(
        _env_file=None,
        demo_mode=True,
        editor_password="editor-demo",
        journalist_password="journalist-demo",
        cookie_secure=False,
        workflow_database_url=f"sqlite:///{tmp_path / 'workflow.sqlite3'}",
        auth_database_path=str(tmp_path / "auth.sqlite3"),
        media_ru_dir=str(media_ru),
        media_ua_dir=str(media_ua),
        lease_seconds=120,
        renew_seconds=30,
    )
    app = create_app(settings)
    with TestClient(app) as editor_client:
        # A second cookie jar shares the already-started application, rather
        # than running the same app's lifespan twice concurrently.
        journalist_client = TestClient(app)
        try:
            yield Pilot(
                app=app,
                settings=settings,
                editor=login(editor_client, "editor"),
                journalist=login(journalist_client, "journalist"),
            )
        finally:
            journalist_client.close()
