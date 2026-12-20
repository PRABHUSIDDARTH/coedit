// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
async function mount(el: React.ReactElement) {
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(el));
}
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; window.history.replaceState(null, "", "/"); });
const input = (name: string) => document.querySelector<HTMLInputElement>(`input[name="${name}"]`)!;
async function type(name: string, value: string) {
  const el = input(name);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function submit() { await act(async () => { document.querySelector("form")!.requestSubmit(); }); }

const mutate = vi.hoisted(() => vi.fn());
vi.mock("@/api/auth", () => ({ useForgotPassword: () => ({ isPending: false, mutateAsync: mutate }) }));
import { ForgotForm } from "./forgot-form";

const SAME = "If that address has an account, we've sent a link.";
beforeEach(() => { mutate.mockReset(); });

describe("forgot password form", () => {
  it("shows the same confirmation when the request succeeds", async () => {
    mutate.mockResolvedValue({});
    await mount(createElement(ForgotForm));
    await type("email", "known@example.com"); await submit();
    expect(mutate).toHaveBeenCalledWith({ email: "known@example.com" });
    expect(document.body.textContent).toContain(SAME);
  });
  it("shows that same text when the server errors, so nothing can be learned from the answer", async () => {
    mutate.mockImplementation(async () => { throw new ApiError(500, "boom"); });
    await mount(createElement(ForgotForm));
    await type("email", "nobody@example.com");
    await submit();
    expect(document.body.textContent).toContain(SAME);
    expect(document.body.textContent).not.toContain("boom");
  });
  it("never repeats the address back as if it existed", async () => {
    mutate.mockResolvedValue({});
    await mount(createElement(ForgotForm));
    await type("email", "known@example.com"); await submit();
    expect(document.body.textContent).not.toContain("known@example.com");
  });
  it("says so when rate limited, because that does not depend on the address", async () => {
    mutate.mockImplementation(async () => { throw new ApiError(429, "Too many attempts. Try again later."); });
    await mount(createElement(ForgotForm));
    await type("email", "a@example.com"); await submit();
    expect(document.body.textContent).toContain("Too many attempts");
    expect(document.body.textContent).not.toContain(SAME);
  });
  it("does not send an obviously malformed address", async () => {
    await mount(createElement(ForgotForm));
    await type("email", "not-an-email"); await submit();
    expect(mutate).not.toHaveBeenCalled();
    expect(document.querySelector('[role="alert"], #email-err')).not.toBeNull();
  });
});
