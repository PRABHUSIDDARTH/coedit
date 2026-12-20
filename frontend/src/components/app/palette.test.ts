// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ resolvedTheme: "light", setTheme: vi.fn() }) }));
vi.mock("@/hooks/use-workspace", () => ({ useCurrentWorkspace: () => ({ tree: { data: undefined } }) }));

import { CommandPalette } from "./palette";
import { useUi } from "@/stores/ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
// cmdk measures and scrolls; jsdom has neither
(globalThis as { ResizeObserver?: unknown }).ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} };
Element.prototype.scrollIntoView ??= () => {};

let root: Root;
beforeEach(async () => {
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  useUi.getState().setPaletteOpen(false);
  await act(async () => root.render(createElement(CommandPalette)));
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

describe("CommandPalette", () => {
  it("opens with Ctrl+K without crashing and lists the go-to entries", async () => {
    await act(async () => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true })); });
    expect(document.body.textContent).toContain("Home");
    expect(document.body.textContent).toContain("Settings");
    expect(document.querySelector("[data-slot='command-input']")).not.toBeNull();
  });
});
