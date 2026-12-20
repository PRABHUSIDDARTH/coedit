// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import type { Workspace } from "@/api/workspaces";

const h = vi.hoisted(() => ({ rename: vi.fn(), remove: vi.fn(), push: vi.fn(), setWorkspaceId: vi.fn() }));
vi.mock("@/api/workspaces", () => ({
  useRenameWorkspace: () => ({ isPending: false, mutate: h.rename }),
  useDeleteWorkspace: () => ({ isPending: false, mutate: h.remove }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: h.push }) }));
vi.mock("@/stores/ui", () => ({ useUi: (select: (s: { setWorkspaceId: typeof h.setWorkspaceId }) => unknown) => select({ setWorkspaceId: h.setWorkspaceId }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { WorkspaceAdmin } from "./workspace-admin";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const WS: Workspace = { id: "w1", name: "Team Falcon", role: "owner" } as Workspace;
let root: Root;

async function mount(ws: Workspace) {
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(createElement(WorkspaceAdmin, { workspace: ws })));
}
beforeEach(() => { for (const f of Object.values(h)) f.mockReset(); });
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

const $ = <T extends Element>(sel: string) => document.querySelector<T>(sel);
const deleteButton = () => [...document.querySelectorAll("button")].find((b) => b.textContent === "Delete this workspace")!;
const renameButton = () => [...document.querySelectorAll("button")].find((b) => b.textContent === "Rename")!;
async function type(input: HTMLInputElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const submit = (button: HTMLButtonElement) => act(async () => { button.form!.requestSubmit(button); });

describe("WorkspaceAdmin", () => {
  it("shows editors and viewers a note instead of the forms", async () => {
    await mount({ ...WS, role: "editor" });
    expect(document.body.textContent).toContain("Only owners can rename or delete");
    expect($("#delete-confirm")).toBeNull();
  });

  it("renames with the trimmed name, only when it changed", async () => {
    await mount(WS);
    expect(renameButton().disabled).toBe(true);
    await type($<HTMLInputElement>("#workspace-name")!, "  Team Kestrel ");
    expect(renameButton().disabled).toBe(false);
    await submit(renameButton());
    expect(h.rename.mock.calls[0][0]).toBe("Team Kestrel");
  });

  it("deletes only after the exact name is typed, then leaves the workspace", async () => {
    await mount(WS);
    const confirm = $<HTMLInputElement>("#delete-confirm")!;
    expect(deleteButton().disabled).toBe(true);
    await type(confirm, "team falcon");
    expect(deleteButton().disabled).toBe(true);
    await type(confirm, "Team Falcon");
    expect(deleteButton().disabled).toBe(false);

    h.remove.mockImplementation((_v, opts) => opts.onSuccess());
    await submit(deleteButton());
    expect(h.remove).toHaveBeenCalledOnce();
    expect(h.setWorkspaceId).toHaveBeenCalledWith("");
    expect(h.push).toHaveBeenCalledWith("/app");
  });

  it("shows why a delete was refused, under the button", async () => {
    await mount(WS);
    await type($<HTMLInputElement>("#delete-confirm")!, "Team Falcon");
    h.remove.mockImplementation((_v, opts) => opts.onError(new ApiError(409, "A Council run is still working in this workspace. Wait for it to finish, then delete.")));
    await submit(deleteButton());
    expect($('[role="alert"]')?.textContent).toContain("Council run is still working");
    expect(h.push).not.toHaveBeenCalled();
  });
});
