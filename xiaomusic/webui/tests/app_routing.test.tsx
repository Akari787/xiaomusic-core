// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";

vi.mock("../src/pages/HomePage", () => ({
  HomePage: () => <div data-testid="home-marker">HOME_PAGE</div>,
}));

vi.mock("../src/pages/DiagnosticsPage", () => ({
  DiagnosticsPage: () => <div data-testid="diagnostics-marker">DIAGNOSTICS_PAGE</div>,
}));

import { App } from "../src/App";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe("App routing", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    window.location.hash = "";
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
    window.location.hash = "";
  });

  it("renders home by default and links diagnostics", async () => {
    await act(async () => {
      root.render(<App />);
    });
    expect(container.querySelector('[data-testid="home-marker"]')).not.toBeNull();
    expect(container.querySelector('a[href="/webui/#/diagnostics"]')).not.toBeNull();
  });

  it("renders diagnostics on hash route", async () => {
    window.location.hash = "#/diagnostics";
    await act(async () => {
      root.render(<App />);
    });
    expect(container.querySelector('[data-testid="diagnostics-marker"]')).not.toBeNull();
    expect(container.querySelector('[data-testid="home-marker"]')).toBeNull();
  });
});
