import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/services/apiClient", () => ({
  apiGetJson: vi.fn(),
  apiPostJson: vi.fn(),
}));

import { apiGetJson, apiPostJson } from "../src/services/apiClient";
import { fetchAuthStatus, logoutAuth, reloadAuthRuntime } from "../src/services/auth";

const mockedGet = vi.mocked(apiGetJson);
const mockedPost = vi.mocked(apiPostJson);

describe("auth service", () => {
  beforeEach(() => {
    mockedGet.mockReset();
    mockedPost.mockReset();
    mockedGet.mockResolvedValue({ code: 0, message: "ok", data: { runtime_auth_ready: true }, request_id: "r" });
    mockedPost.mockResolvedValue({ code: 0, message: "ok", data: {}, request_id: "r" });
  });

  it("uses the v2 /auth endpoints", async () => {
    await fetchAuthStatus();
    await reloadAuthRuntime();
    await logoutAuth();

    expect(mockedGet).toHaveBeenCalledWith("/api/v2/auth");
    expect(mockedPost).toHaveBeenCalledWith("/api/v2/auth/refresh", {});
    expect(mockedPost).toHaveBeenCalledWith("/api/v2/auth/logout", {});
  });

  it("unwraps the envelope and reports failures as success=false", async () => {
    expect(await fetchAuthStatus()).toEqual({ runtime_auth_ready: true });
    mockedPost.mockResolvedValueOnce({ code: 50001, message: "auth manager unavailable", data: {}, request_id: "r" });
    const out = await reloadAuthRuntime();
    expect(out.success).toBe(false);
    expect(out.error).toBe("auth manager unavailable");
  });
});
