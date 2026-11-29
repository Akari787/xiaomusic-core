import { describe, expect, it, vi, beforeEach } from "vitest";

// Mock apiClient with safe wrappers
vi.mock("../src/services/apiClient", () => ({
  apiGetJson: vi.fn(),
  apiPostJson: vi.fn(),
  apiPutJson: vi.fn(),
}));

import { apiGetJson, apiPostJson, apiPutJson } from "../src/services/apiClient";
import {
  fetchSources,
  reloadSources,
  enableSource,
  disableSource,
} from "../src/services/sources";

const mockedGet = vi.mocked(apiGetJson);
const mockedPost = vi.mocked(apiPostJson);
const mockedPut = vi.mocked(apiPutJson);

describe("sources service", () => {
  beforeEach(() => {
    mockedGet.mockReset();
    mockedPost.mockReset();
    mockedPut.mockReset();
    mockedGet.mockResolvedValue({ code: 0, message: "ok", data: {}, request_id: "rid" });
    mockedPost.mockResolvedValue({ code: 0, message: "ok", data: {}, request_id: "rid" });
    mockedPut.mockResolvedValue({ code: 0, message: "ok", data: {}, request_id: "rid" });
  });

  it("fetchSources calls GET /api/v2/sources", async () => {
    await fetchSources();
    expect(mockedGet).toHaveBeenCalledWith("/api/v2/sources");
    expect(mockedGet).toHaveBeenCalledTimes(1);
  });

  it("reloadSources calls POST /api/v2/sources/reload", async () => {
    await reloadSources();
    expect(mockedPost).toHaveBeenCalledWith("/api/v2/sources/reload", {});
    expect(mockedPost).toHaveBeenCalledTimes(1);
  });

  it("enableSource calls PUT /api/v2/sources/{name} enabled=true", async () => {
    await enableSource("test-plugin");
    expect(mockedPut).toHaveBeenCalledWith(
      "/api/v2/sources/test-plugin",
      { enabled: true },
    );
    expect(mockedPut).toHaveBeenCalledTimes(1);
  });

  it("disableSource calls PUT /api/v2/sources/{name} enabled=false", async () => {
    await disableSource("test-plugin");
    expect(mockedPut).toHaveBeenCalledWith(
      "/api/v2/sources/test-plugin",
      { enabled: false },
    );
    expect(mockedPut).toHaveBeenCalledTimes(1);
  });

  it("enableSource encodes special characters in name", async () => {
    await enableSource("my plugin/with?special");
    expect(mockedPut).toHaveBeenCalledWith(
      "/api/v2/sources/my%20plugin%2Fwith%3Fspecial",
      { enabled: true },
    );
  });
});
