from __future__ import annotations

from fastapi import FastAPI

from xiaomusic.api.routers import register_routers


def test_removed_device_wrappers_and_v1_are_not_registered() -> None:
    app = FastAPI()
    register_routers(app)
    paths = set(app.openapi()["paths"])
    removed = {
        "/cmd", "/cmdstatus", "/device_list", "/getvolume", "/getplayerstatus",
        "/setvolume", "/playtts", "/device/stop", "/api/v1/play",
    }
    assert paths.isdisjoint(removed)
    assert "/api/v2/devices" in paths
