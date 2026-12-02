"""API v2 device/playback slice. v1 and its event channel remain unchanged."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from xiaomusic.api.api_error import ApiError
from xiaomusic.api.models.v2 import (
    PlayModeRequest,
    PlayV2Request,
    PlayV2Response,
    SleepTimerRequest,
    StateV2Response,
    VolumeRequest,
)
from xiaomusic.api.routers import v2_events as v1
from xiaomusic.api.routers.v1_shared import (
    _api_ok,
    _api_response,
    _get_facade,
    _get_xiaomusic,
    _map_public_endpoint_exception,
    _next_request_id,
    configured_device_snapshot,
)
from xiaomusic.const import (
    PLAY_TYPE_ALL,
    PLAY_TYPE_ONE,
    PLAY_TYPE_RND,
    PLAY_TYPE_SEQ,
    PLAY_TYPE_SIN,
)
from xiaomusic.events import DEVICE_CONFIG_CHANGED
from xiaomusic.playback.target_router import TargetRouteError, route_target


class _V2Route(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await original(request)
            except RequestValidationError as exc:
                errors = exc.errors()
                for error in errors:
                    ctx = error.get("ctx") if isinstance(error, dict) else None
                    if isinstance(ctx, dict) and "error" in ctx:
                        ctx["error"] = str(ctx["error"])
                return JSONResponse(
                    status_code=422,
                    content=_api_response(
                        50001,
                        "invalid request",
                        {
                            "error_code": "E_INVALID_REQUEST",
                            "stage": "request",
                            "detail": errors,
                        },
                        _next_request_id(request.headers.get("X-Request-ID")),
                    ),
                )

        return handler


router = APIRouter(prefix="/api/v2", route_class=_V2Route)


def _require_device(device_id: str, request_id: str):
    xm = _get_xiaomusic()
    if not xm.did_exist(device_id):
        raise ApiError(
            code=40004,
            message="device not found",
            data={"error_code": "E_DEVICE_NOT_FOUND", "stage": "request"},
            request_id=request_id,
        )
    return xm


_MODE_HANDLERS = v1._PLAY_MODE_HANDLERS
_PLAY_MODES = {
    PLAY_TYPE_ONE: "one",
    PLAY_TYPE_ALL: "all",
    PLAY_TYPE_RND: "random",
    PLAY_TYPE_SIN: "single",
    PLAY_TYPE_SEQ: "sequence",
}


def _error(exc: Exception, rid: str, *, operation: str = "operation") -> JSONResponse:
    if isinstance(exc, TargetRouteError):
        return JSONResponse(
            status_code=exc.status_code,
            content=_api_response(
                40401 if exc.status_code == 404 else 40001,
                str(exc),
                {"error_code": exc.error_code, "stage": "request"},
                rid,
            ),
        )
    if isinstance(exc, ApiError) and exc.code == 40004:
        status = 404
    elif isinstance(exc, (ValueError, ApiError)):
        status = 400
    else:
        status = 200
    body = _map_public_endpoint_exception(
        exc,
        rid,
        default_error_code=f"E_{operation.upper()}_FAILED",
        default_stage="dispatch",
        default_message=f"{operation} failed",
    )
    return JSONResponse(status_code=status, content=body)


def _selected_route(device_id: str, target: str | None, playlist: str | None):
    xm = _get_xiaomusic()
    device = xm.device_manager.devices.get(device_id)
    device_state = getattr(device, "device", None)
    remembered = getattr(device_state, "playlist2music", {}) or {}
    return route_target(
        target,
        playlist,
        music_library=xm.music_library,
        remembered_tracks=remembered,
        online_references=getattr(xm, "_online_plugin_reference_store", None),
        shuffle=getattr(device_state, "play_type", None) == PLAY_TYPE_RND,
    )


@router.post("/devices/{device_id}/play")
async def play(device_id: str, data: PlayV2Request):
    rid = _next_request_id(None)
    try:
        _require_device(device_id, rid)
        route = _selected_route(device_id, data.target, data.playlist)
        facade = _get_facade()
        result = (
            await facade.resolve_target(route, request_id=rid)
            if data.dry_run
            else await facade.play_target(device_id, route, request_id=rid)
        )
        return _api_ok(
            PlayV2Response.model_validate(result).model_dump(), request_id=rid
        )
    except Exception as exc:
        return _error(exc, rid, operation="play")


async def _control(device_id: str, action: str):
    rid = _next_request_id(None)
    try:
        _require_device(device_id, rid)
        out = await getattr(_get_facade(), action)(device_id, request_id=rid)
        return _api_ok(
            {k: v for k, v in out.items() if k != "request_id"}, request_id=rid
        )
    except Exception as exc:
        return _error(exc, rid, operation=action)


@router.post("/devices/{device_id}/stop")
async def stop(device_id: str):
    return await _control(device_id, "stop")


@router.post("/devices/{device_id}/next")
async def next_track(device_id: str):
    return await _control(device_id, "next")


@router.post("/devices/{device_id}/previous")
async def previous_track(device_id: str):
    return await _control(device_id, "previous")


@router.put("/devices/{device_id}/volume")
async def volume(device_id: str, data: VolumeRequest):
    rid = _next_request_id(None)
    try:
        _require_device(device_id, rid)
        out = await _get_facade().set_volume(device_id, data.volume, request_id=rid)
        return _api_ok(
            {k: v for k, v in out.items() if k != "request_id"}, request_id=rid
        )
    except Exception as exc:
        return _error(exc, rid, operation="volume")


@router.put("/devices/{device_id}/play-mode")
async def play_mode(device_id: str, data: PlayModeRequest):
    rid = _next_request_id(None)
    try:
        xm = _require_device(device_id, rid)
        await getattr(xm, _MODE_HANDLERS[data.mode])(
            did=device_id, refresh_playlist=True
        )
        return _api_ok(
            {"status": "ok", "device_id": device_id, "play_mode": data.mode},
            request_id=rid,
        )
    except Exception as exc:
        return _error(exc, rid, operation="play_mode")


@router.put("/devices/{device_id}/sleep-timer")
async def sleep_timer(device_id: str, data: SleepTimerRequest):
    rid = _next_request_id(None)
    try:
        xm = _require_device(device_id, rid)
        if data.minutes == 0:
            # stop_after_minute(0) would stop right away; v2 0 means cancel.
            xm.cancel_stop_timer(did=device_id)
        else:
            await xm.stop_after_minute(did=device_id, arg1=data.minutes)
        return _api_ok(
            {"status": "ok", "device_id": device_id, "minutes": data.minutes},
            request_id=rid,
        )
    except Exception as exc:
        return _error(exc, rid, operation="sleep_timer")


@router.get("/devices")
async def devices():
    rid = _next_request_id(None)
    try:
        return _api_ok(
            {"devices": configured_device_snapshot(_get_xiaomusic())}, request_id=rid
        )
    except Exception as exc:
        return _error(exc, rid, operation="devices")


def _up_next(
    xm: Any, device: Any, playlist: str, current_index: int | None
) -> list[dict[str, str]]:
    queue = getattr(device, "_queue_dispatch", None)
    if (
        queue is None
        or queue.sid != getattr(device, "_play_session_id", None)
        or queue.superseded
    ):
        return []
    entries = list(queue.names.items())
    start = next(
        (i for i, (index, _) in enumerate(entries) if index == current_index), None
    )
    if start is None:
        return []
    library = getattr(xm, "music_library", None)
    items = library.get_playlist_items(playlist) if library and playlist else []
    by_name = {
        str(item.get("legacy_name") or item.get("display_name") or ""): item
        for item in items
    }
    out = []
    for _index, title in entries[start + 1 : start + 6]:
        member = by_name.get(title, {})
        out.append(
            {
                "id": str(member.get("entity_id") or member.get("item_id") or ""),
                "title": title,
            }
        )
    return out


def _member_index(members: list[dict[str, Any]], track: dict[str, Any] | None):
    """Position of the current track in the playlist as the library lists it.

    The device's own index points into the dispatch order, which random mode
    shuffles (and resets on stop), so it is not a stable public position.
    """
    if not track:
        return None
    track_id, title = track.get("id") or "", track.get("title") or ""
    for i, member in enumerate(members):
        if track_id and track_id in {member.get("entity_id"), member.get("item_id")}:
            return i
    for i, member in enumerate(members):
        if title and title in {member.get("legacy_name"), member.get("display_name")}:
            return i
    return None


def _state_projection(snapshot: dict[str, Any], xm: Any) -> dict[str, Any]:
    did = str(snapshot.get("device_id") or "")
    device = getattr(getattr(xm, "device_manager", None), "devices", {}).get(did)
    track = snapshot.get("track") or None
    public_track = None
    if isinstance(track, dict):
        source = str(track.get("source") or "")
        public_track = {
            "id": str(track.get("entity_id") or track.get("id") or ""),
            "title": str(track.get("title") or ""),
            "source": {
                "local_library": "local",
                "online_plugin": "online",
                "direct_url": "direct",
            }.get(source, source)
            or None,
        }
    context = snapshot.get("context") or None
    playlist_name = str(context.get("name") or "") if isinstance(context, dict) else ""
    # Dispatch position (the shuffled order in random mode); only for up_next.
    dispatch_index = context.get("current_index") if isinstance(context, dict) else None
    library = getattr(xm, "music_library", None)
    members = (
        library.get_playlist_items(playlist_name) if library and playlist_name else []
    )
    index = _member_index(members, public_track)
    # A one-off link (no playlist) leaves the device's fallback playlist
    # ("全部") behind; a track that is not a member is not playing from it.
    from_playlist = bool(playlist_name) and not (
        public_track and members and index is None
    )
    playlist = (
        {"name": playlist_name, "index": index, "length": len(members)}
        if from_playlist
        else None
    )
    state = str(snapshot.get("transport_state") or "idle")
    if state not in {
        "idle",
        "starting",
        "switching",
        "playing",
        "stopping",
        "stopped",
        "error",
    }:
        state = "idle"
    failure = None
    if state == "error" and device is not None:
        runtime = device.get_runtime_state()
        failure = (
            str(getattr(getattr(runtime, "failure", None), "reason", "") or "") or None
        )
    mode_value = getattr(getattr(device, "device", None), "play_type", PLAY_TYPE_ALL)
    session = str(snapshot.get("play_session_id") or "")
    return StateV2Response.model_validate(
        {
            "device_id": did,
            "revision": int(snapshot.get("revision") or 0),
            "session": f"{v1.SERVER_INSTANCE_ID}:{session}",
            "state": state,
            "track": public_track,
            "playlist": playlist,
            "position_ms": int(snapshot.get("position_ms") or 0),
            "duration_ms": int(snapshot.get("duration_ms") or 0),
            "volume": int(snapshot.get("volume") or 0),
            "play_mode": _PLAY_MODES.get(mode_value, "all"),
            "up_next": (
                _up_next(xm, device, playlist_name, dispatch_index) if device else []
            ),
            "error": failure,
            "snapshot_at_ms": int(snapshot.get("snapshot_at_ms") or 0),
        }
    ).model_dump()


@router.get("/devices/{device_id}/state")
async def state(device_id: str):
    rid = _next_request_id(None)
    try:
        xm = _require_device(device_id, rid)
        snapshot = await _get_facade().build_player_state_snapshot(device_id)
        return _api_ok(_state_projection(snapshot, xm), request_id=rid)
    except Exception as exc:
        return _error(exc, rid, operation="state")


def _encode_event(snapshot: dict[str, Any], sequence: int) -> bytes:
    state = _state_projection(snapshot, _get_xiaomusic())
    payload = json.dumps(state, ensure_ascii=False)
    event_id = f"{state['session']}:{state['revision']}:{sequence}"
    return f"event: player_state\nid: {event_id}\ndata: {payload}\n\n".encode()


@router.get("/devices/{device_id}/events")
async def events(request: Request, device_id: str):
    rid = _next_request_id(None)
    try:
        xm = _require_device(device_id, rid)
    except Exception as exc:
        return _error(exc, rid, operation="events")
    event_bus = getattr(xm, "event_bus", None)

    async def event_generator():
        channel = subscriber = None
        config_queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        sequence = 0
        last_snapshot = None

        def config_changed(**kwargs):
            changed_did = kwargs.get("device_id")
            if changed_did is not None and changed_did != device_id:
                return
            if config_queue.empty():
                config_queue.put_nowait(None)

        if event_bus is not None:
            event_bus.subscribe(DEVICE_CONFIG_CHANGED, config_changed)
        try:
            channel, subscriber = await v1._register_player_stream_subscriber(
                device_id, event_bus
            )
            initial = await channel.initial_for(subscriber)
            last_snapshot = initial
            yield b"retry: 5000\n\n" + _encode_event(initial, sequence)
            while not await request.is_disconnected():
                player_task = asyncio.create_task(subscriber.queue.get())
                config_task = asyncio.create_task(config_queue.get())
                try:
                    await asyncio.wait(
                        {player_task, config_task},
                        timeout=15,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    for task in (player_task, config_task):
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(
                        player_task, config_task, return_exceptions=True
                    )
                # A task can finish between wait() returning and cancel();
                # use its own state so a dequeued snapshot is never dropped.
                player_ready = player_task.done() and not player_task.cancelled()
                config_ready = config_task.done() and not config_task.cancelled()
                if not (player_ready or config_ready):
                    yield v1.SSE_HEARTBEAT
                    continue
                if player_ready:
                    snapshot = player_task.result()
                    if v1._snapshot_is_newer(snapshot, last_snapshot):
                        last_snapshot = snapshot
                        sequence += 1
                        yield _encode_event(snapshot, sequence)
                if config_ready:
                    # Config changes do not advance the facade's v1 revision;
                    # v2 still emits the latest play-mode/volume snapshot.
                    fresh = await _get_facade().build_player_state_snapshot(device_id)
                    last_snapshot = v1._public_snapshot(fresh)
                    sequence += 1
                    yield _encode_event(last_snapshot, sequence)
        except asyncio.CancelledError:
            raise
        finally:
            if event_bus is not None:
                event_bus.unsubscribe(DEVICE_CONFIG_CHANGED, config_changed)
            if channel is not None and subscriber is not None:
                await v1._release_player_stream_subscriber(
                    device_id, channel, subscriber
                )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
