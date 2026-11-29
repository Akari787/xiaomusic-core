import { apiPostJson } from "./apiClient";
import { unwrap, type ApiEnvelope } from "./envelope";

// WebUI helper endpoints (API v2).

export async function fetchQrcode<T extends object>(): Promise<T> {
  return unwrap(await apiPostJson<ApiEnvelope<T>>("/api/v2/auth/qrcode", {})) as T;
}

export async function cleanTempDir<T extends object>(): Promise<T> {
  return unwrap(await apiPostJson<ApiEnvelope<T>>("/api/v2/system/clean-temp", {})) as T;
}
