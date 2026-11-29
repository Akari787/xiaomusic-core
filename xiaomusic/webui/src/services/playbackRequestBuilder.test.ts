import { describe, expect, it } from "vitest";
import fixtures from "./playback_contract_fixtures.json";
import {
  buildLinkPlayRequest,
  buildOnlineSearchPlayRequest,
  buildPlaylistPlayRequest,
} from "./playbackRequestBuilder";

describe("playback request builder (API v2)", () => {
  it("sends a link as the target and nothing else", () => {
    expect(buildLinkPlayRequest(" https://example.com/audio.mp3 ")).toEqual(fixtures.link);
  });

  it("requires a playable search id and never falls back to the title", () => {
    expect(() => buildOnlineSearchPlayRequest({ id: null })).toThrow("no formal playback reference");
    expect(buildOnlineSearchPlayRequest({ id: "online:opq_fixture_token" })).toEqual(fixtures.online_plugin);
  });

  it("plays a playlist from a track or from its remembered position", () => {
    expect(buildPlaylistPlayRequest("Fixture List", "jellyfin:fixture", "Song")).toEqual(fixtures.playlist_track);
    expect(buildPlaylistPlayRequest("Fixture List", null, "")).toEqual(fixtures.playlist_only);
  });
});
