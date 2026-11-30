"""Queries shared by the v2 library, search and system routes."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from typing import Any

from fastapi import Query

from xiaomusic import __version__
from xiaomusic.api.routers.v1_shared import (
    _api_ok,
    _api_response,
    _bad_request,
    _get_xiaomusic,
    _map_structured_endpoint_exception,
    _next_request_id,
    _runtime_auth_ready_v1,
    configured_device_snapshot,
)
from xiaomusic.core.source.online_plugin_reference_store import (
    OnlinePluginReferenceStore,
)


async def _settings_snapshot(include_devices: bool) -> dict[str, Any]:
    xm = _get_xiaomusic()
    config_data = asdict(xm.getconfig())
    config_data["httpauth_password"] = "******"
    service = getattr(xm, "online_music_service", None)
    jf = getattr(service, "jellyfin_client", None)
    jf_status = jf.login_status() if jf is not None else {}
    config_data["jellyfin_logged_in"] = bool(jf_status.get("logged_in"))
    config_data["jellyfin_username"] = str(jf_status.get("username") or "")
    token_available = False
    try:
        ts = getattr(xm, "token_store", None)
        token = ts.get() if ts is not None else {}
        st = token.get("serviceToken") or token.get("yetAnotherServiceToken")
        token_available = bool(token.get("userId") and token.get("passToken") and token.get("ssecurity") and st)
    except Exception:
        token_available = False
    config_data["auth_token_available"] = token_available
    config_data["auth_runtime_ready"] = await _runtime_auth_ready_v1()
    device_ids = [part.strip() for part in str(config_data.get("mi_did") or "").split(",") if part.strip()]
    devices = configured_device_snapshot(xm) if include_devices else []
    return {"settings": config_data, "device_ids": device_ids, "devices": devices}


async def api_v1_system_status():
    request_id = _next_request_id(None)
    try:
        xm = _get_xiaomusic()
        rows = configured_device_snapshot(xm)
        return _api_ok({
            "status": "ok", "version": __version__, "devices_count": len(rows),
            "runtime_devices_count": len(getattr(getattr(xm, "device_manager", None), "devices", {}) or {}),
        }, request_id=request_id)
    except Exception as exc:
        return _map_structured_endpoint_exception(exc, request_id, default_error_code="E_SYSTEM_STATUS_FAILED", default_stage="system", default_message="system status query failed")


async def api_v1_system_settings(request_id: str | None = None):
    rid = _next_request_id(request_id)
    try:
        return _api_ok(await _settings_snapshot(include_devices=True), request_id=rid)
    except Exception as exc:
        return _map_structured_endpoint_exception(exc, rid, default_error_code="E_SYSTEM_SETTINGS_QUERY_FAILED", default_stage="system", default_message="system settings query failed")


async def api_v1_library_playlists(request_id: str | None = None):
    rid = _next_request_id(request_id)
    try:
        from xiaomusic.playback.facade import build_track_id

        music_library = getattr(_get_xiaomusic(), "music_library", None)
        raw_playlists = _get_xiaomusic().music_library.get_music_list()
        all_music = getattr(music_library, "all_music", {}) if music_library else {}
        playlist_items = music_library.get_playlist_items() if music_library and hasattr(music_library, "get_playlist_items") else {}
        playlists_with_ids = {}
        if isinstance(raw_playlists, dict):
            for name, songs in raw_playlists.items():
                if isinstance(songs, list):
                    structured_items = playlist_items.get(name) if isinstance(playlist_items, dict) else None
                    items = []
                    if isinstance(structured_items, list) and structured_items:
                        members_by_legacy = {
                            str(item.get("legacy_name") or item.get("display_name") or "").strip(): item
                            for item in structured_items if isinstance(item, dict)
                        }
                        for idx, title in enumerate(songs):
                            member = members_by_legacy.get(str(title or "").strip(), {})
                            identity_hint = str(member.get("entity_id") or member.get("source_item_id") or member.get("item_id") or "").strip()
                            item_id = str(member.get("item_id") or "").strip() or build_track_id(name, idx, str(title or ""), identity_hint=identity_hint)
                            items.append({"id": item_id, "entity_id": str(member.get("entity_id") or "").strip(), "title": str(member.get("display_name") or title or "")})
                    else:
                        for idx, title in enumerate(songs):
                            identity_hint = str(all_music.get(title) or "").strip() if isinstance(all_music, dict) else ""
                            items.append({"id": build_track_id(name, idx, title, identity_hint=identity_hint), "title": title})
                    playlists_with_ids[name] = items
                else:
                    playlists_with_ids[name] = songs
        return _api_ok({"playlists": playlists_with_ids}, request_id=rid)
    except Exception as exc:
        return _map_structured_endpoint_exception(exc, rid, default_error_code="E_LIBRARY_PLAYLISTS_QUERY_FAILED", default_stage="library", default_message="library playlists query failed")


async def api_v1_library_music_info(name: str = Query(""), entity_id: str = Query(""), request_id: str | None = None):
    rid = _next_request_id(request_id)
    try:
        music_name = str(name or "").strip()
        requested_entity_id = str(entity_id or "").strip()
        if not music_name and not requested_entity_id:
            raise _bad_request(rid, "name or entity_id is required", field="name")
        xm = _get_xiaomusic()
        music_library = xm.music_library
        if requested_entity_id:
            resolver = getattr(music_library, "get_legacy_name_for_entity", None)
            if callable(resolver):
                music_name = str(resolver(requested_entity_id) or "").strip()
        if not music_name:
            raise _bad_request(rid, "name or entity_id is required", field="name")
        if requested_entity_id and hasattr(music_library, "get_music_url_by_entity"):
            url, _ = await music_library.get_music_url_by_entity(requested_entity_id)
            tags = await music_library.get_music_tags_by_entity(requested_entity_id)
        else:
            url, _ = await music_library.get_music_url(music_name)
            tags = await music_library.get_music_tags(music_name)
        duration_seconds = 0.0
        if isinstance(tags, dict):
            try:
                duration_seconds = float(tags.get("duration") or 0)
            except Exception:
                duration_seconds = 0.0
        resolved_entity_id = requested_entity_id
        if not resolved_entity_id:
            resolver = getattr(music_library, "resolve_entity_id_by_name", None)
            if callable(resolver):
                resolved_entity_id = str(resolver(music_name) or "").strip()
        return _api_ok({"name": music_name, "entity_id": resolved_entity_id, "url": url, "duration_seconds": duration_seconds}, request_id=rid)
    except Exception as exc:
        return _map_structured_endpoint_exception(exc, rid, default_error_code="E_LIBRARY_MUSIC_INFO_FAILED", default_stage="library", default_message="library music-info query failed")


def _get_online_plugin_reference_store(xiaomusic) -> OnlinePluginReferenceStore:
    store = getattr(xiaomusic, "_online_plugin_reference_store", None)
    if not isinstance(store, OnlinePluginReferenceStore):
        store = OnlinePluginReferenceStore()
        xiaomusic._online_plugin_reference_store = store
    return store


def _build_online_search_item(raw: dict[str, Any], store: OnlinePluginReferenceStore, enabled_js_plugins: set[str]) -> dict[str, Any]:
    item = {"name": str(raw.get("name") or ""), "title": str(raw.get("title") or raw.get("name") or ""), "artist": str(raw.get("artist") or "")}
    platform = str(raw.get("platform") or "").strip()
    raw_media_id = str(raw.get("media_id") or raw.get("id") or raw.get("songmid") or raw.get("songid") or "").strip()
    source = str(raw.get("source") or "").strip().lower()
    platform_lower = platform.lower()
    is_known_non_js_source = source in {"openapi", "jellyfin"} or platform_lower.startswith(("openapi", "jellyfin"))
    is_enabled_js_plugin = platform in enabled_js_plugins
    if platform and raw_media_id and not is_known_non_js_source and is_enabled_js_plugin:
        token = store.put(raw)
        public_media_id = "opm_" + hashlib.sha256(f"{platform}\0{raw_media_id}".encode()).hexdigest()[:24]
        item["play_reference"] = {"query": token, "source_hint": "online_plugin", "media_id": public_media_id, "title": item["title"]}
    return item


async def api_v1_search_online(keyword: str = Query(""), plugin: str = Query("all"), page: int = Query(1), limit: int = Query(20), request_id: str | None = None):
    rid = _next_request_id(request_id)
    try:
        query = str(keyword or "").strip()
        if not query:
            raise _bad_request(rid, "keyword is required", field="keyword")
        xiaomusic = _get_xiaomusic()
        reference_store = _get_online_plugin_reference_store(xiaomusic)
        js_plugin_manager = getattr(xiaomusic, "js_plugin_manager", None)
        enabled_js_plugins = set()
        if js_plugin_manager is not None:
            get_enabled_plugins = getattr(js_plugin_manager, "get_enabled_plugins", None)
            if callable(get_enabled_plugins):
                enabled_js_plugins = {str(name).strip() for name in get_enabled_plugins() if str(name).strip()}
        result = await xiaomusic.get_music_list_online(keyword=query, plugin=str(plugin or "all"), page=int(page), limit=int(limit))
        if isinstance(result, dict) and result.get("success") is False:
            return _api_response(10000, str(result.get("error") or "online search failed"), {"error_code": "E_SEARCH_ONLINE_FAILED", "stage": "system"}, rid)
        items: list[dict[str, Any]] = []
        for raw in list((result or {}).get("data") or []):
            if isinstance(raw, dict):
                items.append(_build_online_search_item(raw, reference_store, enabled_js_plugins))
        return _api_ok({"items": items, "total": int((result or {}).get("total") or len(items))}, request_id=rid)
    except Exception as exc:
        return _map_structured_endpoint_exception(exc, rid, default_error_code="E_SEARCH_ONLINE_FAILED", default_stage="system", default_message="online search failed")
