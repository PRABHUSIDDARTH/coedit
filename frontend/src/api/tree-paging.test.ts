import { afterEach, expect, test, vi } from "vitest";
import { fetchTree } from "./workspaces";

afterEach(() => vi.unstubAllGlobals());

const file = (id: string) => ({ id, folder_id: null, name: id, kind: "doc", current_version: null, updated_at: "" });

test("follows next_after until the last page and keeps the first page's folders", async () => {
  const pages: Record<string, unknown> = {
    "/api/workspaces/w/tree": { role: "owner", folders: [{ id: "f", parent_id: null, name: "F" }], files: [file("a")], next_after: "a" },
    "/api/workspaces/w/tree?after=a": { role: "owner", folders: [], files: [file("b")], next_after: "b" },
    "/api/workspaces/w/tree?after=b": { role: "owner", folders: [], files: [file("c")], next_after: null },
  };
  const fn = vi.fn(async (url: string) => new Response(JSON.stringify(pages[url]), { status: 200 }));
  vi.stubGlobal("fetch", fn);
  const tree = await fetchTree("w");
  expect(fn).toHaveBeenCalledTimes(3);
  expect(tree.files.map((f) => f.id)).toEqual(["a", "b", "c"]);
  expect(tree.folders.map((f) => f.id)).toEqual(["f"]);
  expect(tree.role).toBe("owner");
});

test("a single page is one request", async () => {
  const fn = vi.fn(async () => new Response(JSON.stringify({ role: "viewer", folders: [], files: [], next_after: null }), { status: 200 }));
  vi.stubGlobal("fetch", fn);
  await fetchTree("w");
  expect(fn).toHaveBeenCalledTimes(1);
});
