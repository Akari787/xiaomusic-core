"""Resolve a v2 playback target without dispatching a device command.

URL source selection deliberately stays with the existing source registry.  This
module only validates library identities and playlist membership before a play
request reaches the facade/coordinator.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse


class TargetRouteError(ValueError):
    def __init__(self, message: str, *, status_code: int, error_code: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


@dataclass(frozen=True)
class TargetRoute:
    query: str
    source_hint: str = "auto"
    title: str = ""
    entity_id: str = ""
    playlist: str = ""
    item_id: str = ""
    source_payload: dict[str, Any] = field(default_factory=dict)
    # Position in the playlist as the library lists it (not the shuffled
    # dispatch order) and the playlist's length; None without a playlist.
    playlist_index: int | None = None
    playlist_length: int | None = None

    @property
    def mode(self) -> str:
        return "queue" if self.playlist else "single"


def _missing(message: str) -> TargetRouteError:
    return TargetRouteError(message, status_code=404, error_code="E_TARGET_NOT_FOUND")


def _invalid(message: str) -> TargetRouteError:
    return TargetRouteError(message, status_code=400, error_code="E_INVALID_TARGET")


def _member_name(member: dict[str, Any]) -> str:
    return str(member.get("legacy_name") or member.get("display_name") or "").strip()


def _matches_member(
    member: dict[str, Any], target: str, entity_id: str, entities: Any
) -> bool:
    if entity_id and member.get("entity_id") == entity_id:
        return True
    if target in {
        str(member.get("item_id") or ""),
        _member_name(member),
        str(member.get("display_name") or "").strip(),
    }:
        return True
    entity = entities.get(str(member.get("entity_id") or "")) or {}
    return target in {
        str(entity.get("origin_url") or ""),
        str(entity.get("path") or ""),
    }


def _entity_payload(
    entity: dict[str, Any], *, title: str, member: dict[str, Any] | None
) -> dict[str, Any]:
    payload = dict(entity)
    payload["title"] = title
    if entity.get("origin_url"):
        payload["url"] = str(entity["origin_url"])
    if entity.get("source_item_id"):
        payload["id"] = str(entity["source_item_id"])
    if member is not None:
        payload["item_id"] = str(member.get("item_id") or "")
        payload["playlist_item_id"] = payload["item_id"]
    return payload


def route_target(
    target: str | None,
    playlist: str | None,
    *,
    music_library: Any,
    remembered_tracks: dict[str, str] | None = None,
    online_references: Any = None,
    shuffle: bool = False,
) -> TargetRoute:
    """Validate target/playlist and return inputs for the existing play chain.

    A missing library entity, playlist, or song name is never silently
    reinterpreted as an unrelated URL or standalone track.

    With only a playlist, ``shuffle`` (the device is in random mode) starts at
    a random member; otherwise at the remembered member or the first one.
    """
    target = str(target or "").strip()
    playlist = str(playlist or "").strip()
    if not target and not playlist:
        raise _invalid("target or playlist is required")

    members: list[dict[str, Any]] = []
    if playlist:
        playlists = getattr(music_library, "music_list", {})
        if playlist not in playlists:
            raise _missing(f"playlist '{playlist}' not found")
        members = list(music_library.get_playlist_items(playlist) or [])
        if not members:
            raise _missing(f"playlist '{playlist}' has no tracks")

    entities = getattr(music_library, "music_entities", {})
    entity: dict[str, Any] = {}
    source_hint = "auto"
    title = target
    entity_id = ""
    selected: dict[str, Any] | None = None

    if not target and shuffle:
        selected = random.choice(members)
        target = str(selected.get("entity_id") or _member_name(selected))
    elif not target:
        remembered = str((remembered_tracks or {}).get(playlist) or "").strip()
        selected = next(
            (
                m
                for m in members
                if remembered
                and remembered
                in {_member_name(m), str(m.get("display_name") or "").strip()}
            ),
            members[0],
        )
        target = str(selected.get("entity_id") or _member_name(selected))

    if target.startswith(("jellyfin:", "local:")):
        record = entities.get(target)
        if not isinstance(record, dict):
            raise _missing(f"track '{target}' not found")
        entity = dict(record)
        entity_id = target
        title = str(entity.get("canonical_name") or target)
        source_hint = "jellyfin" if target.startswith("jellyfin:") else "local_library"
    elif target.startswith("online:"):
        reference = target.removeprefix("online:")
        if not reference or online_references is None:
            raise _missing(f"online track '{target}' not found")
        try:
            item = online_references.get(reference)
        except Exception as exc:
            raise _missing(f"online track '{target}' not found") from exc
        if not isinstance(item, dict):
            raise _missing(f"online track '{target}' not found")
        title = str(item.get("title") or item.get("name") or target)
        source_hint = "online_plugin"
        target = reference
    elif urlparse(target).scheme.lower() in {"http", "https"}:
        # Registry.can_resolve selects jellyfin/site_media/direct_url; .m3u8
        # currently falls through to direct_url (no radio plugin in 1a).
        pass
    elif (
        target.startswith("file://")
        or "/" in target
        or "\\" in target
        or target.lower().endswith((".mp3", ".m4a", ".flac", ".ogg", ".wav", ".aac"))
    ):
        source_hint = "local_library"
    else:
        matches = music_library.find_real_music_name(target, n=1)
        if not matches:
            raise _missing(f"track name '{target}' not found")
        title = str(matches[0])
        target = title
        entity_id = str(
            getattr(music_library, "legacy_name_to_entity", {}).get(title) or ""
        )
        if entity_id:
            entity = dict(entities.get(entity_id) or {})
            if entity_id.startswith("jellyfin:"):
                source_hint = "jellyfin"
            elif entity_id.startswith("local:"):
                source_hint = "local_library"
        else:
            source_hint = "local_library"

    if playlist:
        selected = next(
            (m for m in members if _matches_member(m, target, entity_id, entities)),
            None,
        )
        if selected is None:
            raise _invalid(f"target '{target}' is not in playlist '{playlist}'")
        entity_id = str(selected.get("entity_id") or entity_id)
        if not entity and entity_id:
            entity = dict(entities.get(entity_id) or {})
        title = _member_name(selected) or title
        if entity:
            # Queue dispatch uses the playlist's legacy track name. Keep URL
            # targets as URLs so the source registry still selects the source.
            if source_hint not in {"auto", "online_plugin"}:
                target = title
            source = str(entity.get("source") or "").lower()
            if source == "local" and source_hint != "auto":
                source_hint = "local_library"
        else:
            target = title

    payload = _entity_payload(entity, title=title, member=selected) if entity else {}
    return TargetRoute(
        query=target,
        source_hint=source_hint,
        title=title,
        entity_id=entity_id,
        playlist=playlist,
        item_id=str(selected.get("item_id") or "") if selected else "",
        source_payload=payload,
        playlist_index=members.index(selected) if playlist and selected else None,
        playlist_length=len(members) if playlist else None,
    )
