"""API v2 library, sources, system, auth and diagnostics (slice 1b).

These routes mount the existing handlers on the v2 paths and give every
JSON answer the v1 envelope ``{code, message, data, request_id}``. The old
handlers answer in several shapes (v1 envelope, ``success/error``, raw dicts,
HTTPException); :func:`_normalize` maps them all to one. v1 and the legacy
routes are left unchanged until the WebUI and Node-RED have moved to v2.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from xiaomusic.api.models.v2 import SourceToggleRequest
from xiaomusic.api.routers import system
from xiaomusic.api.routers import v2_queries as v1
from xiaomusic.api.routers.v1_shared import (
    _DIAG_METHOD_MAP,
    _api_ok,
    _api_response,
    _get_facade,
    _get_xiaomusic,
    _map_structured_endpoint_exception,
    _next_request_id,
    auth_status_v1_svc,
    diag_query_svc,
    sources_delete_svc,
    sources_disable_svc,
    sources_enable_svc,
    sources_list_svc,
    sources_reload_svc,
    sources_upload_svc,
)
from xiaomusic.api.routers.v2 import _V2Route
from xiaomusic.utils.file_utils import clean_temp_dir

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", route_class=_V2Route)

_ENVELOPE_KEYS = {"code", "message", "data", "request_id"}
_STATUS_CODES = {400: 40001, 401: 40101, 403: 40301, 404: 40401, 409: 40901}
_FAVORITES = "收藏"
# Fields the WebUI must never send back through a settings save.
_JELLYFIN_SECRET_FIELDS = (
    "jellyfin_password",
    "jellyfin_api_key",
    "jellyfin_user_id",
    "jellyfin_logged_in",
    "jellyfin_username",
)


def _fail(status: int, message: str, rid: str, operation: str, **data: Any):
    code = _STATUS_CODES.get(status, 50001 if status >= 500 else 10000)
    body = _api_response(
        code,
        message,
        {"error_code": f"E_{operation.upper()}_FAILED", "stage": operation, **data},
        rid,
    )
    return JSONResponse(status_code=status, content=body)


def _normalize(result: Any, rid: str, operation: str):
    """Give a legacy handler's answer the v2 envelope (files pass through)."""
    if isinstance(result, Response) and not isinstance(result, JSONResponse):
        return result
    status = 200
    body = result
    if isinstance(result, JSONResponse):
        status = result.status_code
        body = json.loads(bytes(result.body) or b"{}")
    if isinstance(body, dict) and _ENVELOPE_KEYS <= body.keys():
        return body if status < 400 else JSONResponse(status_code=status, content=body)
    if not isinstance(body, dict):
        body = {"value": body}
    if status >= 400 or body.get("success") is False or body.get("ok") is False:
        message = str(body.get("error") or body.get("message") or f"{operation} failed")
        return _fail(status if status >= 400 else 200, message, rid, operation)
    data = {
        k: v
        for k, v in body.items()
        if k not in {"success", "ok", "error_code"}
        and not (k == "message" and v is None)
    }
    return _api_ok(data, request_id=rid)


async def _call(operation: str, func, *args, **kwargs):
    rid = _next_request_id(None)
    try:
        return _normalize(await func(*args, **kwargs), rid, operation)
    except HTTPException as exc:
        return _fail(exc.status_code, str(exc.detail), rid, operation)
    except Exception as exc:
        return _map_structured_endpoint_exception(
            exc,
            rid,
            default_error_code=f"E_{operation.upper()}_FAILED",
            default_stage=operation,
            default_message=f"{operation} failed",
        )


def _sync(func):
    async def run(*args, **kwargs):
        return _api_ok(func(*args, **kwargs), request_id=_next_request_id(None))

    return run


# ── 4.3 Library and search ─────────────────────────────────────────────


def _track_rows(items: Any) -> list[dict[str, Any]]:
    """Playlist rows keyed by track id (the library entity id) - the same id
    the state's ``track.id`` carries and ``play`` accepts as target."""
    return [
        {"id": str(t.get("entity_id") or t.get("id") or ""), "title": t.get("title")}
        for t in items or []
        if isinstance(t, dict)
    ]


@router.get("/library/playlists")
async def library_playlists():
    async def run():
        out = await v1.api_v1_library_playlists()
        if out.get("code") != 0:
            return out
        playlists = (out.get("data") or {}).get("playlists") or {}
        rows = {name: _track_rows(items) for name, items in playlists.items()}
        return _api_ok({"playlists": rows}, request_id=out["request_id"])

    return await _call("library", run)


@router.get("/library/playlists/{name}")
async def library_playlist(name: str):
    async def run():
        out = await v1.api_v1_library_playlists()
        playlists = (out.get("data") or {}).get("playlists") or {}
        if out.get("code") != 0:
            return out
        if name not in playlists:
            raise HTTPException(status_code=404, detail=f"playlist '{name}' not found")
        tracks = _track_rows(playlists[name])
        return _api_ok({"name": name, "tracks": tracks}, request_id=out["request_id"])

    return await _call("library", run)


def _is_entity_id(track_id: str) -> bool:
    return track_id.startswith(("jellyfin:", "local:"))


@router.get("/library/tracks/{track_id:path}")
async def library_track(track_id: str):
    if _is_entity_id(track_id):
        return await _call(
            "library", v1.api_v1_library_music_info, name="", entity_id=track_id
        )
    return await _call(
        "library", v1.api_v1_library_music_info, name=track_id, entity_id=""
    )


@router.post("/library/refresh")
async def library_refresh():
    async def run():
        await _get_xiaomusic().gen_music_list()
        return {"refreshed": True}

    return await _call("library", run)


def _favorite_name(track_id: str) -> str:
    library = _get_xiaomusic().music_library
    name = track_id
    if _is_entity_id(track_id):
        resolver = getattr(library, "get_legacy_name_for_entity", None)
        name = str(resolver(track_id) or "") if callable(resolver) else ""
    if not name or name not in getattr(library, "all_music", {}):
        raise HTTPException(status_code=404, detail=f"track '{track_id}' not found")
    return name


@router.put("/library/favorites/{track_id:path}")
async def favorites_add(track_id: str):
    async def run():
        name = _favorite_name(track_id)
        _get_xiaomusic().music_library.play_list_add_music(_FAVORITES, [name])
        return {"track_id": track_id, "title": name, "favorite": True}

    return await _call("favorites", run)


@router.delete("/library/favorites/{track_id:path}")
async def favorites_remove(track_id: str):
    async def run():
        name = _favorite_name(track_id)
        _get_xiaomusic().music_library.play_list_del_music(_FAVORITES, [name])
        return {"track_id": track_id, "title": name, "favorite": False}

    return await _call("favorites", run)


def _library_hits(xm: Any, query: str, limit: int) -> list[dict[str, Any]]:
    """Library tracks whose name contains every word of the query; the id is
    the entity id that ``play`` accepts as target."""
    library = getattr(xm, "music_library", None)
    entities = getattr(library, "music_entities", None) or {}
    words = [w for w in query.casefold().split() if w]
    hits = []
    for entity_id, record in list(entities.items()):
        name = str(record.get("canonical_name") or "")
        if record.get("media_type", "music") != "music" or not name:
            continue
        if all(w in name.casefold() for w in words):
            extra = record.get("extra") or {}
            hits.append(
                {
                    "id": str(entity_id),
                    "title": name,
                    "artist": str(extra.get("artist") or ""),
                    "source": str(record.get("source") or "") or None,
                }
            )
            if len(hits) >= limit:
                break
    return hits


@router.get("/search")
async def search(
    q: str = Query(""),
    plugin: str = Query("all"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    """Library matches first (first page only), then online plugin hits."""

    async def run():
        rid = _next_request_id(None)
        query = q.strip()
        if not query:
            return _fail(400, "q is required", rid, "search")
        items = []
        if page == 1 and plugin == "all":
            try:
                items = _library_hits(_get_xiaomusic(), query, limit)
            except Exception as exc:  # the online part still answers
                log.warning("v2 search: library lookup failed: %s", exc)
        out = await v1.api_v1_search_online(
            keyword=query, plugin=plugin, page=page, limit=limit
        )
        if out.get("code") != 0:
            # Online search is optional (no plugin installed is normal).
            if items:
                return _api_ok({"items": items, "total": len(items)}, request_id=rid)
            return out
        online = []
        for raw in (out.get("data") or {}).get("items") or []:
            ref = raw.get("play_reference") or {}
            online.append(
                {
                    # Playable items carry an id that /play accepts as target.
                    "id": f"online:{ref['query']}" if ref.get("query") else None,
                    "title": raw.get("title") or raw.get("name") or "",
                    "artist": raw.get("artist") or "",
                    "source": "online",
                }
            )
        total = (out.get("data") or {}).get("total", len(online))
        return _api_ok(
            {"items": items + online, "total": len(items) + int(total or 0)},
            request_id=rid,
        )

    return await _call("search", run)


# ── 4.4 Source plugins ─────────────────────────────────────────────────


@router.get("/sources")
async def sources():
    return await _call("sources", _sync(sources_list_svc))


@router.post("/sources")
async def sources_upload(file: UploadFile = File(...)):
    async def run():
        return sources_upload_svc(file.filename or "", await file.read())

    return await _call("sources", run)


@router.post("/sources/reload")
async def sources_reload():
    return await _call("sources", _sync(sources_reload_svc))


@router.put("/sources/{name}")
async def sources_toggle(name: str, data: SourceToggleRequest):
    svc = sources_enable_svc if data.enabled else sources_disable_svc
    return await _call("sources", _sync(svc), name)


@router.delete("/sources/{name}")
async def sources_delete(name: str):
    return await _call("sources", _sync(sources_delete_svc), name)


# ── 4.5 System, auth and diagnostics ───────────────────────────────────


@router.get("/system/status")
async def system_status():
    return await _call("system", v1.api_v1_system_status)


@router.get("/system/settings")
async def system_settings():
    return await _call("settings", v1.api_v1_system_settings)


@router.patch("/system/settings")
async def system_settings_patch(request: Request):
    """Change one or more settings (replaces v1 ``settings`` and ``settings/item``).

    Only the keys sent are changed (unknown keys are ignored and listed). The save path is v1's full save: the
    config is applied, written and the runtime re-initialised, so a single
    key behaves the same as the WebUI's whole-form save.
    """

    async def run():
        try:
            body = json.loads((await request.body()).decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError) as err:
            raise HTTPException(status_code=400, detail="invalid JSON") from err
        if not isinstance(body, dict) or not body:
            raise HTTPException(
                status_code=400,
                detail="a JSON object with at least one setting is required",
            )
        settings = dict(body)
        xm = _get_xiaomusic()
        if "device_ids" in settings:
            ids = settings.pop("device_ids")
            if not isinstance(ids, list):
                raise HTTPException(status_code=400, detail="device_ids must be a list")
            settings["mi_did"] = ",".join(str(i).strip() for i in ids if str(i).strip())
        if settings.get("httpauth_password") in {"******", ""}:
            settings.pop("httpauth_password")
        for key in _JELLYFIN_SECRET_FIELDS:
            settings.pop(key, None)
        config_obj = xm.getconfig()
        # The WebUI sends the whole form back, including read-only fields
        # (login state, derived values); those are reported, not applied.
        ignored = sorted(
            k for k in settings if k not in config_obj.__dataclass_fields__
        )
        settings = {k: v for k, v in settings.items() if k not in ignored}
        if not settings:
            raise HTTPException(
                status_code=400, detail="no known setting in the request"
            )
        await xm.saveconfig(settings)
        if any(config_obj.is_http_server_config(k) for k in settings):
            from xiaomusic.api.app import app
            from xiaomusic.api.dependencies import reset_http_server

            reset_http_server(app)
        return {"updated": sorted(settings), "ignored": ignored}

    return await _call("settings", run)


@router.post("/system/clean-temp")
async def system_clean_temp():
    async def run():
        await clean_temp_dir(_get_xiaomusic().config)
        return {"cleaned": True}

    return await _call("system", run)


@router.get("/auth")
async def auth():
    """Xiaomi login state: the WebUI's payload plus the v1 public status."""

    async def run():
        return {
            **(await auth_status_v1_svc()),
            **(await system._build_auth_status_payload()),
        }

    return await _call("auth", run)


@router.post("/auth/qrcode")
async def auth_qrcode():
    return await _call("auth", system.get_qrcode)


@router.post("/auth/refresh")
async def auth_refresh():
    return await _call("auth", system.auth_refresh)


@router.post("/auth/logout")
async def auth_logout():
    return await _call("auth", system.auth_logout)


@router.get("/jellyfin")
async def jellyfin_status():
    return await _call("jellyfin", system.jellyfin_status)


@router.post("/jellyfin")
async def jellyfin_login(request: Request):
    return await _call("jellyfin", system.jellyfin_login, request)


@router.delete("/jellyfin")
async def jellyfin_logout():
    return await _call("jellyfin", system.jellyfin_logout)


@router.post("/jellyfin/sync")
async def jellyfin_sync():
    return await _call("jellyfin", system.jellyfin_sync)


@router.get("/diagnostics")
async def diagnostics(device_id: str | None = Query(None)):
    """Runtime self-check plus the auth debug states.

    ``device_id`` adds a reachability probe of that speaker (the old
    ``control/probe``); without it nothing is sent to any device.
    """

    async def run():
        out = await system.diagnostics()
        data = dict(out) if isinstance(out, dict) else {"summary": out}
        data["auth_debug"] = {key: diag_query_svc(key) for key in _DIAG_METHOD_MAP}
        if device_id:
            if not _get_xiaomusic().did_exist(device_id):
                raise HTTPException(status_code=404, detail="device not found")
            probe = await _get_facade().probe(device_id)
            data["probe"] = {k: v for k, v in probe.items() if k != "request_id"}
        return data

    return await _call("diagnostics", run)


@router.get("/diagnostics/log")
async def diagnostics_log():
    rid = _next_request_id(None)
    try:
        out = system.downloadlog()
        if isinstance(out, dict):  # the legacy handler's "File not found."
            return _fail(404, "log file not found", rid, "diagnostics")
        return _normalize(out, rid, "diagnostics")
    except HTTPException as exc:
        return _fail(exc.status_code, str(exc.detail), rid, "diagnostics")
