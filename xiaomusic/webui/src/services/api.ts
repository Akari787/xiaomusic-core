import {
  apiDeleteJson,
  apiGetJson,
  apiGetJsonWithStatus,
  apiPatchJson,
  apiPostJson,
  apiPutJson,
} from "./apiClient";
import type { ApiEnvelope } from "./envelope";

// API v2 (docs/api/api_v2_proposal.md). Devices are in the path; every JSON
// answer is the envelope {code, message, data, request_id}.

const V2 = "/api/v2";

export type { ApiEnvelope } from "./envelope";
export { unwrap } from "./envelope";

export interface ControlData {
  status?: string;
  device_id?: string;
  transport?: string;
  reachable?: boolean;
  stage?: string;
  error_code?: string;
}

export interface PlayTargetRequest {
  /** Library id (jellyfin:… / local:…), online:<ref>, URL, path or song name. */
  target?: string;
  playlist?: string;
  dry_run?: boolean;
}

export interface PlayTargetData {
  accepted?: boolean;
  source?: string;
  mode?: "queue" | "single";
  track?: { id: string; title: string; source?: string | null };
  playlist?: { name: string; index: number | null; length: number | null } | null;
}

export type PlayMode = "one" | "all" | "random" | "single" | "sequence";

export type TransportState = "idle" | "starting" | "switching" | "playing" | "stopping" | "stopped" | "error";

/** The v2 state as the server sends it (section 4.2). */
export interface PlayerStateV2 {
  device_id: string;
  revision: number;
  session: string;
  state: TransportState;
  track: { id: string; title: string; source: string | null } | null;
  playlist: { name: string; index: number | null; length: number } | null;
  position_ms: number;
  duration_ms: number;
  volume: number;
  play_mode: PlayMode;
  up_next: Array<{ id: string; title: string }>;
  error: string | null;
  snapshot_at_ms: number;
}

export interface PlayerStateTrack {
  id: string;
  entity_id?: string;
  title: string;
  artist?: string;
  album?: string;
  source?: string;
}

export interface PlayerStateContext {
  id: string;
  name: string;
  current_index: number | null;
}

/**
 * The player state the pages work with. `session` is split into the server
 * instance (restart epoch) and the play session, which the snapshot ordering
 * and progress interpolation key on.
 */
export interface PlayerStateData {
  device_id: string;
  server_instance_id: string;
  revision: number;
  play_session_id: string;
  transport_state: TransportState;
  track: PlayerStateTrack | null;
  context: PlayerStateContext | null;
  position_ms: number;
  duration_ms: number;
  volume: number;
  snapshot_at_ms: number;
  play_mode?: PlayMode;
  up_next?: Array<{ id: string; title: string }>;
  error?: string | null;
}

export function fromV2State(state: PlayerStateV2): PlayerStateData {
  const session = String(state.session || "");
  const cut = session.indexOf(":");
  const track = state.track
    ? {
        id: state.track.id,
        entity_id: state.track.id,
        title: state.track.title,
        source: state.track.source ?? undefined,
      }
    : null;
  return {
    device_id: state.device_id,
    server_instance_id: cut >= 0 ? session.slice(0, cut) : session,
    revision: state.revision,
    play_session_id: cut >= 0 ? session.slice(cut + 1) : "",
    transport_state: state.state,
    track,
    context: state.playlist
      ? { id: state.playlist.name, name: state.playlist.name, current_index: state.playlist.index }
      : null,
    position_ms: state.position_ms,
    duration_ms: state.duration_ms,
    volume: state.volume,
    snapshot_at_ms: state.snapshot_at_ms,
    play_mode: state.play_mode,
    up_next: state.up_next || [],
    error: state.error,
  };
}

export interface DeviceRow {
  did?: string;
  device_id: string;
  name?: string;
  model?: string;
  online?: boolean;
  known: boolean;
  runtime_ready: boolean;
  auth_ready: boolean;
  controllable: boolean;
  stream_ready: boolean;
  reachable: boolean | null;
  cloud_device_id?: string;
}

export interface DevicesData {
  devices: DeviceRow[];
}

/** A playlist entry; `id` is the track id that `play` accepts as target. */
export interface PlaylistItem {
  id: string;
  entity_id?: string;
  title: string;
}

export interface LibraryPlaylistsData {
  playlists: Record<string, PlaylistItem[]>;
}

/** A search hit (library first, then online); `id` is a play target, null when not playable. */
export interface OnlineSearchItemData {
  id: string | null;
  title?: string;
  name?: string;
  artist?: string;
  /** jellyfin / local for library tracks, online for plugin hits. */
  source?: string | null;
}

export interface OnlineSearchData {
  items: OnlineSearchItemData[];
  total?: number;
}

export interface SystemStatusData {
  status?: string;
  version?: string;
  devices_count?: number;
  runtime_devices_count?: number;
}

export interface SystemSettingsData {
  settings: Record<string, unknown>;
  device_ids: string[];
  devices: DeviceRow[];
}

export interface SystemSettingsSaveData {
  updated?: string[];
  ignored?: string[];
}

export interface ShutdownTimerData {
  status?: string;
  device_id?: string;
  minutes?: number;
}

export interface FavoritesData {
  track_id?: string;
  title?: string;
  favorite?: boolean;
}

export interface ApiErrorInfo {
  message: string;
  errorCode: string;
  stage: string | null;
  requestId: string;
}

function fallbackEnvelope<T>(message: string): ApiEnvelope<T> {
  return { code: 10000, message, data: {} as T, request_id: "" };
}

async function guard<T>(call: () => Promise<ApiEnvelope<T>>): Promise<ApiEnvelope<T>> {
  try {
    return await call();
  } catch (err) {
    return fallbackEnvelope<T>(err instanceof Error ? err.message : "network error");
  }
}

const get = <T>(path: string) => guard(() => apiGetJson<ApiEnvelope<T>>(path));
const post = <T>(path: string, payload: unknown = {}) => guard(() => apiPostJson<ApiEnvelope<T>>(path, payload));
const put = <T>(path: string, payload: unknown) => guard(() => apiPutJson<ApiEnvelope<T>>(path, payload));
const patch = <T>(path: string, payload: unknown) => guard(() => apiPatchJson<ApiEnvelope<T>>(path, payload));
const del = <T>(path: string) => guard(() => apiDeleteJson<ApiEnvelope<T>>(path));

const device = (deviceId: string) => `${V2}/devices/${encodeURIComponent(deviceId)}`;
// Track ids may contain "/" (local:/app/music/…); keep the slashes, the route takes a path.
const trackPath = (trackId: string) => trackId.split("/").map(encodeURIComponent).join("/");

export function isApiOk<T>(out: ApiEnvelope<T>): boolean {
  return Number(out.code) === 0;
}

export function apiErrorText<T>(out: ApiEnvelope<T>): string {
  const stage = (out.data as { stage?: string })?.stage;
  const stageText = stage ? `阶段=${stage}，` : "";
  return `${stageText}${out.message || "请求失败"}`;
}

export function apiErrorInfo<T>(out: ApiEnvelope<T>): ApiErrorInfo {
  const data = (out.data || {}) as Record<string, unknown>;
  const numCode = Number(out.code ?? 0);
  const codeToErrorCode: Record<number, string> = {
    40001: "E_INVALID_REQUEST",
    40401: "E_TARGET_NOT_FOUND",
    20002: "E_RESOLVE_NONZERO_EXIT",
    30001: "E_STREAM_NOT_FOUND",
    40002: "E_XIAOMI_PLAY_FAILED",
    40004: "E_DEVICE_NOT_FOUND",
  };
  const codeToStage: Record<number, string> = {
    40001: "request",
    40401: "request",
    20002: "resolve",
    30001: "prepare",
    40002: "dispatch",
    40004: "request",
    10000: "system",
  };
  const stage = String(data.stage || "") || (numCode !== 0 ? codeToStage[numCode] || "" : "");
  const errorCode = String(data.error_code || "") || (numCode !== 0 ? codeToErrorCode[numCode] || "" : "");
  return {
    message: String(out.message || data.message || "请求失败"),
    errorCode,
    stage: stage || null,
    requestId: String(out.request_id || ""),
  };
}

// ── devices and playback ──────────────────────────────────────────────

export const getDevices = () => get<DevicesData>(`${V2}/devices`);

export const play = (deviceId: string, request: PlayTargetRequest) =>
  post<PlayTargetData>(`${device(deviceId)}/play`, request);

export const stop = (deviceId: string) => post<ControlData>(`${device(deviceId)}/stop`);
export const next = (deviceId: string) => post<ControlData>(`${device(deviceId)}/next`);
export const previous = (deviceId: string) => post<ControlData>(`${device(deviceId)}/previous`);

export const setVolume = (deviceId: string, volume: number) =>
  put<ControlData>(`${device(deviceId)}/volume`, { volume });

export const setPlayMode = (deviceId: string, mode: PlayMode) =>
  put<ControlData & { play_mode?: PlayMode }>(`${device(deviceId)}/play-mode`, { mode });

export const setShutdownTimer = (deviceId: string, minutes: number) =>
  put<ShutdownTimerData>(`${device(deviceId)}/sleep-timer`, { minutes });

function toPageState(out: ApiEnvelope<PlayerStateV2>): ApiEnvelope<PlayerStateData> {
  if (!isApiOk(out) || !out.data || typeof out.data.session !== "string") {
    return out as unknown as ApiEnvelope<PlayerStateData>;
  }
  return { ...out, data: fromV2State(out.data) };
}

export async function getPlayerState(deviceId: string): Promise<ApiEnvelope<PlayerStateData>> {
  return toPageState(await get<PlayerStateV2>(`${device(deviceId)}/state`));
}

export type PlayerStateStatusResponse = {
  status: number;
  ok: boolean;
  data: ApiEnvelope<PlayerStateData>;
};

export async function getPlayerStateWithStatus(deviceId: string): Promise<PlayerStateStatusResponse> {
  const result = await apiGetJsonWithStatus<ApiEnvelope<PlayerStateV2>>(`${device(deviceId)}/state`, {
    timeoutMs: 8000,
  });
  return { status: result.status, ok: result.ok, data: toPageState(result.data) };
}

export function getPlayerStreamUrl(deviceId: string): string {
  return `${device(deviceId)}/events`;
}

/** Parse one SSE `player_state` event body. */
export function parsePlayerStateEvent(raw: string): PlayerStateData {
  return fromV2State(JSON.parse(raw) as PlayerStateV2);
}

// ── library and search ────────────────────────────────────────────────

export const getLibraryPlaylists = () => get<LibraryPlaylistsData>(`${V2}/library/playlists`);
export const libraryRefresh = () => post<{ refreshed?: boolean }>(`${V2}/library/refresh`);
export const addFavorite = (trackId: string) => put<FavoritesData>(`${V2}/library/favorites/${trackPath(trackId)}`, {});
export const removeFavorite = (trackId: string) => del<FavoritesData>(`${V2}/library/favorites/${trackPath(trackId)}`);
export const searchOnline = (keyword: string) =>
  get<OnlineSearchData>(`${V2}/search?q=${encodeURIComponent(keyword)}&plugin=all&page=1&limit=20`);

// ── system ─────────────────────────────────────────────────────────────

export const getSystemStatus = () => get<SystemStatusData>(`${V2}/system/status`);
export const getSystemSettings = () => get<SystemSettingsData>(`${V2}/system/settings`);

/** Save the settings form: only the keys sent change (PATCH). */
export const saveSystemSettings = (settings: Record<string, unknown>, deviceIds: string[]) =>
  patch<SystemSettingsSaveData>(`${V2}/system/settings`, { ...settings, device_ids: deviceIds });

export const cleanTempDir = () => post<{ cleaned?: boolean }>(`${V2}/system/clean-temp`);
