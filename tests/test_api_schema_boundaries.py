from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from xiaomusic.api.routers import register_routers


def test_public_schema_contains_only_api_v2_business_routes():
    app = FastAPI()
    register_routers(app)
    public = set(app.openapi()["paths"])
    assert public
    assert all(path.startswith("/api/v2/") for path in public)
    assert "/api/proxy/plugin-url" not in public
    assert TestClient(app).post("/api/v1/play", json={}).status_code == 404
