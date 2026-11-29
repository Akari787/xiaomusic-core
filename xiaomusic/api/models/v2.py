"""Public API v2 request and response shapes (device/playback slice)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Radio remains reserved in the response vocabulary; 1a has no radio source
# plugin, so m3u/m3u8 URLs are reported as direct.
BuiltinSource = Literal["jellyfin", "local", "site_media", "radio", "direct", "online"]
PlayMode = Literal["one", "all", "random", "single", "sequence"]
PlayerState = Literal[
    "idle", "starting", "switching", "playing", "stopping", "stopped", "error"
]


class PlayV2Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: str | None = None
    playlist: str | None = None
    dry_run: bool = False

    @field_validator("target", "playlist")
    @classmethod
    def _trim(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class VolumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    volume: int = Field(ge=0, le=100)


class PlayModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: PlayMode


class SleepTimerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: int = Field(ge=0)


class TrackV2(BaseModel):
    id: str
    title: str
    source: str | None = None


class PlaylistV2(BaseModel):
    name: str
    index: int | None = None
    length: int | None = None


class PlayV2Response(BaseModel):
    accepted: bool
    source: BuiltinSource | str  # Installed plugins may add source names.
    mode: Literal["queue", "single"]
    track: TrackV2
    playlist: PlaylistV2 | None


class UpNextTrack(BaseModel):
    id: str
    title: str


class StateV2Response(BaseModel):
    device_id: str
    revision: int
    session: str
    state: PlayerState
    track: TrackV2 | None
    playlist: PlaylistV2 | None
    position_ms: int
    duration_ms: int
    volume: int
    play_mode: PlayMode
    up_next: list[UpNextTrack]
    error: str | None
    snapshot_at_ms: int


class SourceToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
