import { vi } from "vitest";

type Fn = (...args: unknown[]) => unknown;

/** Give a test's raw mock answer the v2 envelope (envelopes pass through;
 * `{success: false}` becomes a failed envelope). */
export function envelope(raw: unknown) {
  if (raw && typeof raw === "object" && typeof (raw as { code?: unknown }).code === "number") {
    return raw;
  }
  const body = (raw || {}) as Record<string, unknown>;
  if (body.success === false) {
    return { code: 10000, message: String(body.message || body.error || "failed"), data: {}, request_id: "rid-mock" };
  }
  return { code: 0, message: "ok", data: body, request_id: "rid-mock" };
}

/** apiClient stand-in: tests program `apiGet` / `apiPost` by path; the JSON
 * helpers the services call delegate to them and wrap the answer. */
export function apiClientMock(fns?: { apiGet?: Fn; apiPost?: Fn }) {
  const apiGet = (fns?.apiGet ?? vi.fn()) as Fn;
  const apiPost = (fns?.apiPost ?? vi.fn()) as Fn;
  // `.then` rather than an async wrapper: one microtask, like the raw mock,
  // so the pages' timing-sensitive tests see the same scheduling.
  const wrap = (f: Fn) => vi.fn((...args: unknown[]) => Promise.resolve(f(...args)).then(envelope));
  return {
    apiGet,
    apiPost,
    apiGetJson: wrap(apiGet),
    apiPostJson: wrap(apiPost),
    apiPutJson: wrap(apiPost),
    apiPatchJson: wrap(apiPost),
    apiDeleteJson: wrap(apiPost),
    apiGetJsonWithStatus: vi.fn(async (path: unknown) => ({ status: 200, ok: true, data: envelope(await apiGet(path)) })),
  };
}
