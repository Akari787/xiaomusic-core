"""Auth invariants that do not depend on removed plugin management routes."""

import base64
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import bcrypt
from fastapi import APIRouter, Depends, FastAPI
from fastapi.security import HTTPBasicCredentials
from fastapi.testclient import TestClient

from xiaomusic.api import dependencies


def _basic(user, password):
    value = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {value}"}


def test_auth_static_files_calls_verification(monkeypatch, tmp_path):
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.txt").write_text("ok", encoding="utf-8")
    password = "static-test-password"
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    monkeypatch.setattr(dependencies, "config", SimpleNamespace(disable_httpauth=False, httpauth_username="admin"))
    monkeypatch.setattr(dependencies, "get_auth_settings", lambda: SimpleNamespace(HTTP_AUTH_HASH=hashed))
    app = FastAPI()
    app.mount("/static", dependencies.AuthStaticFiles(directory=static_dir), name="static")
    client = TestClient(app)
    assert client.get("/static/index.txt").status_code == 401
    assert client.get("/static/index.txt", headers=_basic("admin", password)).text == "ok"


def test_strict_auth_preserves_explicit_username(monkeypatch):
    password = "auth-password"
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    monkeypatch.setattr(dependencies, "config", SimpleNamespace(httpauth_username="existing-user"))
    monkeypatch.setattr(dependencies, "get_auth_settings", lambda: SimpleNamespace(HTTP_AUTH_HASH=hashed))
    credentials = HTTPBasicCredentials(username="existing-user", password=password)
    assert dependencies.strict_verification(credentials) is True


def test_v2_route_supports_no_auth_override():
    app = FastAPI()
    router = APIRouter()

    @router.get("/api/v2/test-auth", dependencies=[Depends(dependencies.verification)])
    def endpoint():
        return {"ok": True}

    app.include_router(router)
    app.dependency_overrides[dependencies.verification] = dependencies.no_verification
    assert TestClient(app).get("/api/v2/test-auth").status_code == 200


def test_config_defaults_are_noauth_and_empty_username():
    env = os.environ.copy()
    env.pop("XIAOMUSIC_DISABLE_HTTPAUTH", None)
    env.pop("XIAOMUSIC_HTTPAUTH_USERNAME", None)
    result = subprocess.run(
        [sys.executable, "-c", "from xiaomusic.config import Config; c=Config(); print(c.disable_httpauth, c.httpauth_username)"],
        cwd=Path(__file__).resolve().parents[1], env=env, check=True,
        capture_output=True, text=True,
    )
    assert result.stdout.strip().split() == ["True"]
