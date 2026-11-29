import { apiGetJson, apiPostJson } from "./apiClient";
import { unwrap, type ApiEnvelope } from "./envelope";

// Xiaomi account login (API v2 /auth).

export type AuthStatusReason =
  | "healthy"
  | "persistent_auth_missing"
  | "short_session_missing"
  | "short_session_rebuild_failed"
  | "runtime_not_ready"
  | "manual_login_required"
  | "persistent_auth_refresh_suspended";

export type CredentialWarning = "unknown_age" | "approaching_expiry" | "refresh_suspended" | "";

export interface AuthStatus {
  success?: boolean;
  token_file?: string;
  auth_token_file?: string;
  token_exists?: boolean;
  token_valid?: boolean;
  cloud_available?: boolean;
  runtime_auth_ready?: boolean;
  persistent_auth_available?: boolean;
  short_session_available?: boolean;
  login_in_progress?: boolean;
  last_error?: string;
  auth_mode?: string;
  auth_locked?: boolean;
  auth_lock_until?: number | null;
  auth_lock_reason?: string;
  status_reason?: AuthStatusReason;
  pass_token_issued_at?: number | null;
  pass_token_age_seconds?: number | null;
  credential_warning?: CredentialWarning;
  status_reason_detail?: string;
  rebuild_failed?: boolean;
  rebuild_error_code?: string;
  rebuild_failed_reason?: string;
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  return unwrap(await apiGetJson<ApiEnvelope<AuthStatus>>("/api/v2/auth"));
}

export async function reloadAuthRuntime(): Promise<Record<string, unknown>> {
  return unwrap(await apiPostJson<ApiEnvelope<Record<string, unknown>>>("/api/v2/auth/refresh", {}));
}

export async function logoutAuth(): Promise<Record<string, unknown>> {
  return unwrap(await apiPostJson<ApiEnvelope<Record<string, unknown>>>("/api/v2/auth/logout", {}));
}
