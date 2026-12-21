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

const h = vi.hoisted(() => ({ profile: vi.fn(), password: vi.fn(), email: vi.fn() }));
const cfg = vi.hoisted(() => ({ mail: true }));
vi.mock("@/api/auth", () => ({
  useMe: () => ({ data: { id: "u1", email: "me@example.com", display_name: "Me", email_verified: true, created_at: "2026-01-01T00:00:00Z" } }),
  useUpdateProfile: () => ({ isPending: false, mutateAsync: h.profile }),
  useChangePassword: () => ({ isPending: false, mutateAsync: h.password }),
  useAuthConfig: () => ({ data: { registration: "closed", mail_enabled: cfg.mail } }),
  useRequestEmailChange: () => ({ isPending: false, mutateAsync: h.email }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import { EmailSection } from "./email-section";
import { PasswordSection } from "./password-section";
import { ProfileSection } from "./profile-section";

beforeEach(() => { h.profile.mockReset(); h.password.mockReset(); h.email.mockReset(); cfg.mail = true; });

describe("profile section", () => {
  it("starts with the current name and saves a new one", async () => {
    h.profile.mockResolvedValue({});
    await mount(createElement(ProfileSection));
    expect(input("display_name").value).toBe("Me");
    await type("display_name", "New Name"); await submit();
    expect(h.profile).toHaveBeenCalledWith({ display_name: "New Name" });
  });
  it("does not save an empty name", async () => {
    await mount(createElement(ProfileSection));
    await type("display_name", "   "); await submit();
    expect(h.profile).not.toHaveBeenCalled();
  });
});

describe("password section", () => {
  it("blocks a new password under 8 characters", async () => {
    await mount(createElement(PasswordSection));
    await type("current_password", "old password"); await type("new_password", "short"); await submit();
    expect(h.password).not.toHaveBeenCalled();
  });
  it("sends both passwords, clears the fields, and surfaces a wrong current password", async () => {
    h.password.mockImplementationOnce(() => Promise.reject(new ApiError(400, "Current password is wrong")));
    await mount(createElement(PasswordSection));
    await type("current_password", "wrong"); await type("new_password", "a brand new password"); await submit();
    expect(h.password).toHaveBeenCalledWith({ current_password: "wrong", new_password: "a brand new password" });
    expect(document.querySelector('[role="alert"]')?.textContent).toContain("Current password is wrong");
    h.password.mockResolvedValueOnce(undefined);
    await type("current_password", "right one"); await submit();
    expect(input("current_password").value).toBe("");
    expect(input("new_password").value).toBe("");
  });
});

describe("email section", () => {
  it("shows the current address and asks for a change with the password", async () => {
    h.email.mockResolvedValue({});
    await mount(createElement(EmailSection));
    expect(document.body.textContent).toContain("me@example.com");
    await type("new_email", "new@example.com"); await type("current_password", "my password"); await submit();
    expect(h.email).toHaveBeenCalledWith({ new_email: "new@example.com", current_password: "my password" });
    expect(document.body.textContent).toContain("new@example.com");
    expect(document.body.textContent).toMatch(/until you open/i);
  });
  it("explains instead of offering a change when the server cannot send mail", async () => {
    cfg.mail = false;
    await mount(createElement(EmailSection));
    expect(document.body.textContent).toMatch(/outgoing mail/i);
    expect(document.querySelector("form")).toBeNull();
  });
  it("does not send a malformed address", async () => {
    await mount(createElement(EmailSection));
    await type("new_email", "nope"); await type("current_password", "pw"); await submit();
    expect(h.email).not.toHaveBeenCalled();
  });
});
