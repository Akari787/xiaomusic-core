from __future__ import annotations

import importlib


def test_import_runtime_and_v2_router_without_cycle():
    runtime_mod = importlib.import_module("xiaomusic.relay.runtime")
    v2_mod = importlib.import_module("xiaomusic.api.routers.v2")
    assert hasattr(runtime_mod, "RelayRuntime")
    assert hasattr(v2_mod, "router")
