"""Pure v2 target routing: source selection stays in the existing plugin registry."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from xiaomusic.adapters.sources.direct_url_source_plugin import DirectUrlSourcePlugin
from xiaomusic.adapters.sources.jellyfin_source_plugin import JellyfinSourcePlugin
from xiaomusic.adapters.sources.site_media_source_plugin import SiteMediaSourcePlugin
from xiaomusic.core.models.media import MediaRequest, PlayOptions
from xiaomusic.core.source.source_registry import SourceRegistry
from xiaomusic.playback.target_router import TargetRouteError, route_target
from xiaomusic.relay.url_classifier import UrlClassifier


class Library:
    def __init__(self):
        self.music_entities = {
            "jellyfin:a": {
                "entity_id": "jellyfin:a",
                "source": "jellyfin",
                "canonical_name": "A",
                "origin_url": "https://jf.test/Audio/a/stream.mp3",
                "source_item_id": "a",
            },
            "jellyfin:b": {
                "entity_id": "jellyfin:b",
                "source": "jellyfin",
                "canonical_name": "B",
                "origin_url": "https://jf.test/Audio/b/stream.mp3",
                "source_item_id": "b",
            },
            "local:c": {
                "entity_id": "local:c",
                "source": "local",
                "canonical_name": "C",
                "path": "/music/c.mp3",
            },
        }
        self.music_list = {"L": ["A", "B"], "local": ["C"]}
        self.members = {
            "L": [
                {"entity_id": "jellyfin:a", "legacy_name": "A", "item_id": "item-a"},
                {"entity_id": "jellyfin:b", "legacy_name": "B", "item_id": "item-b"},
            ],
            "local": [
                {"entity_id": "local:c", "legacy_name": "C", "item_id": "item-c"}
            ],
        }
        self.legacy_name_to_entity = {
            "A": "jellyfin:a",
            "B": "jellyfin:b",
            "C": "local:c",
        }

    def get_playlist_items(self, name):
        return self.members[name]

    def find_real_music_name(self, name, n):
        assert n == 1
        return [name] if name in self.legacy_name_to_entity else []


@pytest.fixture
def library():
    return Library()


def test_jellyfin_and_local_entity_ids(library):
    jf = route_target("jellyfin:a", None, music_library=library)
    assert (jf.source_hint, jf.query, jf.entity_id, jf.mode) == (
        "jellyfin",
        "jellyfin:a",
        "jellyfin:a",
        "single",
    )
    assert jf.source_payload["url"] == "https://jf.test/Audio/a/stream.mp3"
    local = route_target("local:c", None, music_library=library)
    assert (local.source_hint, local.source_payload["path"]) == (
        "local_library",
        "/music/c.mp3",
    )


def test_online_reference_id(library):
    store = SimpleNamespace(
        get=lambda token: {"title": "Online song"} if token == "opq_x" else None
    )
    route = route_target(
        "online:opq_x", None, music_library=library, online_references=store
    )
    assert (route.source_hint, route.query, route.title) == (
        "online_plugin",
        "opq_x",
        "Online song",
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=123",
        "https://jf.test/Audio/a/stream.mp3",
        "https://radio.example/live.m3u8",
        "https://example.test/track.mp3",
    ],
)
def test_urls_stay_auto_for_existing_source_plugins(library, url):
    route = route_target(url, None, music_library=library)
    assert route.query == url
    assert route.source_hint == "auto"


@pytest.mark.parametrize(
    "url,plugin_name",
    [
        ("https://jf.test/Audio/a/stream.mp3", "jellyfin"),
        ("https://www.youtube.com/watch?v=abc", "site_media"),
        ("https://radio.example/live.m3u8", "direct_url"),
        ("https://example.test/song.mp3", "direct_url"),
    ],
)
def test_url_route_uses_registered_plugin_order(library, url, plugin_name):
    route = route_target(url, None, music_library=library)
    classifier = UrlClassifier(jellyfin_base_url="https://jf.test")
    registry = SourceRegistry()
    registry.register(JellyfinSourcePlugin(lambda _: "", classifier))
    registry.register(DirectUrlSourcePlugin(classifier))
    registry.register(SiteMediaSourcePlugin())
    request = MediaRequest.from_payload(
        request_id="test",
        query=route.query,
        source_hint=None,
        device_id=None,
        options=PlayOptions(),
        include_prefer_proxy=False,
    )
    assert registry.get_plugin(None, request).name == plugin_name


def test_local_path_and_filename(library):
    assert (
        route_target("/music/c.mp3", None, music_library=library).source_hint
        == "local_library"
    )
    assert (
        route_target("c.flac", None, music_library=library).source_hint
        == "local_library"
    )


def test_name_lookup_and_not_found(library):
    route = route_target("B", None, music_library=library)
    assert route.entity_id == "jellyfin:b"
    with pytest.raises(TargetRouteError) as exc:
        route_target("nonexistent", None, music_library=library)
    assert exc.value.status_code == 404


def test_target_with_playlist_starts_at_member(library):
    route = route_target("jellyfin:b", "L", music_library=library)
    assert (route.mode, route.playlist, route.query, route.item_id) == (
        "queue",
        "L",
        "B",
        "item-b",
    )


def test_url_target_can_match_playlist_member_without_forcing_source(library):
    url = "https://jf.test/Audio/b/stream.mp3"
    route = route_target(url, "L", music_library=library)
    assert route.query == url
    assert route.source_hint == "auto"
    assert route.entity_id == "jellyfin:b"
    assert route.title == "B"


def test_playlist_only_uses_remembered_member_or_first(library):
    second = route_target(
        None, "L", music_library=library, remembered_tracks={"L": "B"}
    )
    first = route_target(None, "L", music_library=library, remembered_tracks={})
    assert (second.query, first.query) == ("B", "A")


def test_playlist_only_in_random_mode_starts_at_random_member(library, monkeypatch):
    import xiaomusic.playback.target_router as target_router

    monkeypatch.setattr(target_router.random, "choice", lambda members: members[-1])
    route = route_target(
        None, "L", music_library=library, remembered_tracks={"L": "A"}, shuffle=True
    )
    assert route.query == "B"
    assert route.item_id == "item-b"
    assert route.playlist_index == 1


def test_missing_playlist_is_404(library):
    with pytest.raises(TargetRouteError) as exc:
        route_target(None, "absent", music_library=library)
    assert exc.value.status_code == 404


def test_target_not_in_playlist_is_400_without_fallback(library):
    with pytest.raises(TargetRouteError) as exc:
        route_target("local:c", "L", music_library=library)
    assert exc.value.status_code == 400


def test_missing_entity_is_404_even_if_name_fuzzy_matches(library):
    with pytest.raises(TargetRouteError) as exc:
        route_target("jellyfin:absent", None, music_library=library)
    assert exc.value.status_code == 404


def test_no_target_or_playlist_is_400(library):
    with pytest.raises(TargetRouteError) as exc:
        route_target("", "", music_library=library)
    assert exc.value.status_code == 400


def test_playlist_route_reports_library_position_and_length(library):
    route = route_target("jellyfin:b", "L", music_library=library)
    assert (route.playlist_index, route.playlist_length) == (1, 2)
    single = route_target("jellyfin:b", None, music_library=library)
    assert (single.playlist_index, single.playlist_length) == (None, None)


def test_play_result_reports_track_source_and_playlist_position(library):
    from xiaomusic.playback.facade import PlaybackFacade

    route = route_target("jellyfin:b", "L", music_library=library)
    out = PlaybackFacade._target_result(
        route, {"source_plugin": "jellyfin"}, accepted=True
    )
    assert out["track"]["source"] == "jellyfin"
    assert out["playlist"] == {"name": "L", "index": 1, "length": 2}
    direct = PlaybackFacade._target_result(
        route_target("https://x.test/a.m3u8", None, music_library=library),
        {"source_plugin": "direct_url"},
        accepted=True,
    )
    assert (direct["source"], direct["track"]["source"], direct["playlist"]) == (
        "direct",
        "direct",
        None,
    )
