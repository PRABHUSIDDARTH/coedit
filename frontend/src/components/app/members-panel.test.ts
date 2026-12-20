// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";

const mutate = vi.hoisted(() => vi.fn());
vi.mock("@/api/auth", () => ({ useMe: () => ({ data: { id: "u1" } }) }));
vi.mock("@/api/workspaces", () => ({
  useMembers: () => ({ isPending: false, isError: false, data: [{ user_id: "u1", display_name: "Owner", email: "o@example.com", role: "owner" }] }),
  useMemberChange: () => ({ isPending: false, mutate }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { MembersPanel } from "./members-panel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
beforeEach(async () => {
  mutate.mockReset();
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(createElement(MembersPanel, { workspaceId: "w1", myRole: "owner" })));
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

const email = () => document.querySelector<HTMLInputElement>('input[name="email"]')!;
const alert = () => document.querySelector('[role="alert"]');

async function add(value: string) {
  email().value = value;
  await act(async () => { email().form!.requestSubmit(); });
}

describe("adding a member", () => {
  it("shows the server's reason under the form and clears it when the email changes", async () => {
    mutate.mockImplementation((_vars, opts) => opts.onError(new ApiError(404, "No account with that email. Ask them to register first.")));
    await add("nobody@example.com");
    expect(mutate.mock.calls[0][0]).toEqual({ op: "add", email: "nobody@example.com", role: "editor" });
    expect(alert()?.textContent).toBe("No account with that email. Ask them to register first.");
    expect(email().getAttribute("aria-invalid")).toBe("true");

    await act(async () => {
      // React only sees a change made through the native setter
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(email(), "someone@example.com");
      email().dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(alert()).toBeNull();
  });

  it("shows nothing when the add succeeds", async () => {
    mutate.mockImplementation((_vars, opts) => opts.onSuccess());
    await add("teammate@example.com");
    expect(alert()).toBeNull();
  });
});
