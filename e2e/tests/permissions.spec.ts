import { expect, test } from "@playwright/test";
import { addMember, makeFile, makeWorkspace, newUser } from "./helpers";

const H = { "X-Requested-With": "coedit" };

test("roles over the real stack: non-member 404, viewer 403, no cross-workspace reads", async ({ browser }) => {
  const owner = await newUser(browser, "own");
  const viewer = await newUser(browser, "view");
  const stranger = await newUser(browser, "out");
  const ws = await makeWorkspace(owner.ctx.request, "Perms");
  await addMember(owner.ctx.request, ws.id, viewer.acc.email, "viewer");
  const doc = await makeFile(owner.ctx.request, ws.id, "doc", "Secret plan");

  // non-member: nothing leaks, not even existence
  for (const path of [`/api/workspaces/${ws.id}/tree`, `/api/workspaces/${ws.id}`, `/api/files/${doc.id}/scene`]) {
    expect((await stranger.ctx.request.get(path)).status(), path).toBe(404);
  }
  expect((await stranger.ctx.request.post(`/api/workspaces/${ws.id}/files`, { headers: H, data: { name: "x", kind: "doc" } })).status()).toBe(404);
  expect((await stranger.ctx.request.get("/api/workspaces")).status()).toBe(200);
  const mine = await (await stranger.ctx.request.get("/api/workspaces")).json() as { id: string }[];
  expect(mine.map((w) => w.id)).not.toContain(ws.id);

  // viewer: can read, cannot write or manage
  expect((await viewer.ctx.request.get(`/api/workspaces/${ws.id}/tree`)).status()).toBe(200);
  expect((await viewer.ctx.request.post(`/api/workspaces/${ws.id}/files`, { headers: H, data: { name: "x", kind: "doc" } })).status()).toBe(403);
  expect((await viewer.ctx.request.patch(`/api/files/${doc.id}`, { headers: H, data: { name: "renamed" } })).status()).toBe(403);
  expect((await viewer.ctx.request.post(`/api/workspaces/${ws.id}/members`, { headers: H, data: { email: stranger.acc.email, role: "editor" } })).status()).toBe(403);

  // the sync ticket follows the same rules
  expect((await stranger.ctx.request.post(`/api/files/${doc.id}/ticket`, { headers: H })).status()).toBe(404);
  for (const u of [owner, viewer, stranger]) await u.ctx.close();
});
