// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
async function mount(el: React.ReactElement) {
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(el));
}
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; window.history.replaceState(null, "", "/"); });

import { TokenPage } from "./token-page";

const copy = { working: "Checking your link", done: "All set", failed: "That link is invalid", cta: { href: "/app", label: "Continue" } };

describe("token page", () => {
  it("reads the token, calls once, and removes it from the address bar", async () => {
    window.history.replaceState(null, "", "/verify?token=abc123def456ghi789jkl");
    const run = vi.fn().mockResolvedValue(undefined);
    await mount(createElement(TokenPage, { run, ...copy }));
    expect(run).toHaveBeenCalledTimes(1);
    expect(run).toHaveBeenCalledWith("abc123def456ghi789jkl");
    expect(window.location.search).toBe("");
    expect(window.location.href).not.toContain("abc123");
    expect(document.body.textContent).toContain("All set");
  });
  it("shows the failure and offers no success text when the call is refused", async () => {
    window.history.replaceState(null, "", "/verify?token=abc123def456ghi789jkl");
    const run = vi.fn().mockRejectedValue(new ApiError(400, "This link is invalid or has expired"));
    await mount(createElement(TokenPage, { run, ...copy }));
    expect(document.body.textContent).toContain("That link is invalid");
    expect(document.body.textContent).not.toContain("All set");
  });
  it("does not call at all when there is no token in the address", async () => {
    window.history.replaceState(null, "", "/verify");
    const run = vi.fn();
    await mount(createElement(TokenPage, { run, ...copy }));
    expect(run).not.toHaveBeenCalled();
    expect(document.body.textContent).toContain("That link is invalid");
  });
});
