import type { OnlineSearchItemData, PlayTargetRequest } from "./api";

// API v2 has one play entry: the server routes `target` to the right source.

export function buildLinkPlayRequest(url: string): PlayTargetRequest {
  return { target: url.trim() };
}

export function buildOnlineSearchPlayRequest(item: Pick<OnlineSearchItemData, "id">): PlayTargetRequest {
  const target = String(item.id || "").trim();
  if (!target) {
    throw new Error("selected search result has no formal playback reference");
  }
  return { target };
}

export function buildPlaylistPlayRequest(playlist: string, trackId?: string | null, title?: string): PlayTargetRequest {
  const target = String(trackId || title || "").trim();
  return target ? { target, playlist } : { playlist };
}
