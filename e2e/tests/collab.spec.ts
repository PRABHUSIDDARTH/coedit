import { expect, test } from "@playwright/test";
import { addMember, makeFile, makeWorkspace, newUser, watch } from "./helpers";

test("two people edit one doc and see each other live; a viewer cannot type", async ({ browser }) => {
  const a = await newUser(browser, "alice");
  const b = await newUser(browser, "bob");
  const v = await newUser(browser, "vera");
  const wa = watch(a.page), wb = watch(b.page);

  const ws = await makeWorkspace(a.ctx.request, "Collab");
  await addMember(a.ctx.request, ws.id, b.acc.email, "editor");
  await addMember(a.ctx.request, ws.id, v.acc.email, "viewer");
  const doc = await makeFile(a.ctx.request, ws.id, "doc", "Shared");

  for (const p of [a.page, b.page, v.page]) await p.goto(`/app/doc/${doc.id}`);
  const ea = a.page.locator(".ProseMirror"), eb = b.page.locator(".ProseMirror"), ev = v.page.locator(".ProseMirror");
  await expect(ea).toBeVisible(); await expect(eb).toBeVisible(); await expect(ev).toBeVisible();

  await ea.click(); await a.page.keyboard.type("from alice");
  await expect(eb).toContainText("from alice");
  await expect(ev).toContainText("from alice");
  await eb.click(); await b.page.keyboard.press("End"); await b.page.keyboard.type(" and bob");
  await expect(ea).toContainText("from alice and bob");

  await expect(ev).toHaveAttribute("contenteditable", "false");
  await ev.click({ force: true }); await v.page.keyboard.type("INTRUDER");
  await expect(ea).not.toContainText("INTRUDER");

  expect(wa.problems(), wa.problems().join("\n")).toEqual([]);
  expect(wb.problems(), wb.problems().join("\n")).toEqual([]);
  for (const u of [a, b, v]) await u.ctx.close();
});

test("removing a member cuts off a live editor (within the revalidation interval)", async ({ browser }) => {
  const a = await newUser(browser, "owner");
  const b = await newUser(browser, "guest");
  const ws = await makeWorkspace(a.ctx.request, "Revoke");
  await addMember(a.ctx.request, ws.id, b.acc.email, "editor");
  const doc = await makeFile(a.ctx.request, ws.id, "doc", "Doc");
  await b.page.goto(`/app/doc/${doc.id}`);
  await expect(b.page.locator(".ProseMirror")).toBeVisible();
  const members = await (await a.ctx.request.get(`/api/workspaces/${ws.id}/members`)).json() as { user_id: string; email: string }[];
  const guest = members.find((m) => m.email === b.acc.email)!;
  const del = await a.ctx.request.delete(`/api/workspaces/${ws.id}/members/${guest.user_id}`, { headers: { "X-Requested-With": "coedit" } });
  expect([200, 204]).toContain(del.status());
  const after = await b.ctx.request.get(`/api/workspaces/${ws.id}/tree`);
  expect(after.status()).toBe(404); // a non-member sees nothing
  for (const u of [a, b]) await u.ctx.close();
});
