// The API v2 response envelope and the unwrap used by services whose callers
// read the payload directly (auth, QR login, Jellyfin, diagnostics).

export interface ApiEnvelope<T> {
  code: number;
  message: string;
  data: T;
  request_id: string;
}

type Unwrapped<T> = T & { success?: boolean; error?: string; message?: string; detail?: string };

/** The payload of a successful envelope; a failure comes back as
 * `{success: false, error, message, detail}` (plus any error data). */
export function unwrap<T extends object>(out: ApiEnvelope<T> | null | undefined): Unwrapped<T> {
  const data = (out?.data || {}) as T;
  if (out && Number(out.code) === 0) {
    return { ...data };
  }
  const message = out?.message || "请求失败";
  return { ...data, success: false, error: message, message, detail: message };
}
