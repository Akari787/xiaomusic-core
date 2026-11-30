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
    from xiaomusic.api.routers import (
        delivery,
        file,
        relay,
        stream,
        system,
        v2,
        v2_system,
    )

    auth_dep = _verification_dependency()

    # Internal API 与页面入口，不属于 Public API，对外 schema 不暴露。
    app.include_router(system.router, tags=["系统管理"], include_in_schema=False)

    app.include_router(v2.router, tags=["API v2"], dependencies=[auth_dep])
    app.include_router(v2_system.router, tags=["API v2"], dependencies=[auth_dep])
    # Speaker/internal delivery URL: same path, query and auth as the old music router.
    app.include_router(delivery.router, tags=["媒体投递"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(relay.router, tags=["Relay"], dependencies=[auth_dep], include_in_schema=False)
    app.include_router(file.media_router, tags=["媒体访问"], include_in_schema=False)
    app.include_router(stream.router, tags=["媒体访问"], include_in_schema=False)
