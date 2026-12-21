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
const push = vi.hoisted(() => vi.fn());
vi.mock("@/api/auth", () => ({ useResetPassword: () => ({ isPending: false, mutateAsync: mutate }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import { ResetForm } from "./reset-form";

beforeEach(() => { mutate.mockReset(); push.mockReset(); window.history.replaceState(null, "", "/reset-password?token=tok-0123456789abcdefghij"); });

describe("reset password form", () => {
  it("takes the token out of the address bar and sends it with the new password", async () => {
    mutate.mockResolvedValue(undefined);
    await mount(createElement(ResetForm));
    expect(window.location.search).toBe("");
    await type("password", "a brand new password"); await submit();
    expect(mutate).toHaveBeenCalledWith({ token: "tok-0123456789abcdefghij", password: "a brand new password" });
    expect(push).toHaveBeenCalledWith("/login");
  });
  it("blocks a password under 8 characters", async () => {
    await mount(createElement(ResetForm));
    await type("password", "short"); await submit();
    expect(mutate).not.toHaveBeenCalled();
  });
  it("shows the server's reason when the link is no good", async () => {
    mutate.mockImplementation(() => Promise.reject(new ApiError(400, "This link is invalid or has expired")));
    await mount(createElement(ResetForm));
    await type("password", "a brand new password"); await submit();
    expect(document.querySelector('[role="alert"]')?.textContent).toContain("invalid or has expired");
    expect(push).not.toHaveBeenCalled();
  });
});
