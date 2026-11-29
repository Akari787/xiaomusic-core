"""路由注册"""

from __future__ import annotations

from fastapi import Depends


def _verification_dependency():
    from xiaomusic.api.dependencies import verification

    return Depends(verification)

def register_routers(app):
    """注册所有路由到应用

    Args:
        app: FastAPI 应用实例
    """
    from xiaomusic.api import websocket
    from xiaomusic.api.routers import (
        admin,
        diagnostics,
        file,
        music,
        playlist,
        plugin,
        relay,
        stream,
        system,
        v1,
        v2,
        v2_system,
    )

    auth_dep = _verification_dependency()

    # Internal API 与页面入口，不属于 Public API，对外 schema 不暴露。
    app.include_router(system.router, tags=["系统管理"], include_in_schema=False)

    # 正式维护的 API v1 命名空间。
    app.include_router(v1.router, tags=["API v1"], dependencies=[auth_dep])
    app.include_router(v2.router, tags=["API v2"], dependencies=[auth_dep])
    app.include_router(v2_system.router, tags=["API v2"], dependencies=[auth_dep])

    # Admin API v1: source management, auth status (WebUI-visible, in schema).
    app.include_router(admin.router, tags=["Admin API v1"], dependencies=[auth_dep])

    # Internal diagnostics: debug endpoints excluded from public schema.
    app.include_router(diagnostics.router, tags=["Internal Diagnostics"], dependencies=[auth_dep], include_in_schema=False)

    # 非 v1 的业务与辅助路由属于 Internal API，不进入公开 schema。
    app.include_router(music.router, tags=["音乐管理"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(playlist.router, tags=["播放列表"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(relay.router, tags=["Relay"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(file.router, tags=["文件操作"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(file.media_router, tags=["媒体访问"], include_in_schema=False)
    # Signed speaker stream addresses (ADR-0007); anonymous like /music.
    app.include_router(stream.router, tags=["媒体访问"], include_in_schema=False)
    app.include_router(plugin.router, tags=["插件管理"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(websocket.router, tags=["WebSocket"], include_in_schema=False)
