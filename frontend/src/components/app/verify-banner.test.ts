// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
async function mount(el: React.ReactElement) {
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(el));
}
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; window.history.replaceState(null, "", "/"); });

const resend = vi.hoisted(() => vi.fn());
const me = vi.hoisted(() => ({ data: undefined as undefined | { email: string; email_verified: boolean } | null }));
const config = vi.hoisted(() => ({ data: { registration: "closed", mail_enabled: true } as { registration: string; mail_enabled: boolean } | undefined }));
vi.mock("@/api/auth", () => ({ useMe: () => me, useAuthConfig: () => config, useResendVerification: () => ({ isPending: false, mutate: resend }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import { VerifyBanner } from "./verify-banner";

beforeEach(() => { resend.mockReset(); config.data = { registration: "closed", mail_enabled: true }; });

describe("verification banner", () => {
  it("shows for an unverified user and names the address", async () => {
    me.data = { email: "a@example.com", email_verified: false };
    await mount(createElement(VerifyBanner));
    expect(document.body.textContent).toContain("a@example.com");
    expect(document.querySelector("button")).not.toBeNull();
  });
  it("is absent for a verified user, a signed-out user and while loading", async () => {
    for (const data of [{ email: "a@example.com", email_verified: true }, null, undefined]) {
      me.data = data;
      await mount(createElement(VerifyBanner));
      expect(document.body.textContent).toBe("");
      await act(async () => root.unmount()); document.body.innerHTML = "";
    }
    await mount(createElement("div")); // afterEach unmounts a root
  });
  it("promises nothing when the server cannot send mail", async () => {
    me.data = { email: "a@example.com", email_verified: false };
    config.data = { registration: "closed", mail_enabled: false };
    await mount(createElement(VerifyBanner));
    expect(document.body.textContent).toBe("");
  });
  it("waits for the server's answer before saying a link was sent", async () => {
    me.data = { email: "a@example.com", email_verified: false };
    config.data = undefined;
    await mount(createElement(VerifyBanner));
    expect(document.body.textContent).toBe("");
  });
  it("asks for another email when the button is pressed", async () => {
    me.data = { email: "a@example.com", email_verified: false };
    await mount(createElement(VerifyBanner));
    await act(async () => document.querySelector("button")!.click());
    expect(resend).toHaveBeenCalledTimes(1);
  });
});
