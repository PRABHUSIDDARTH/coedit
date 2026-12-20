import { expect, test } from "@playwright/test";
import { makeWorkspace, newUser } from "./helpers";

test("uploaded files download only as attachments, never rendered on our origin", async ({ browser }) => {
  const u = await newUser(browser, "up");
  const ws = await makeWorkspace(u.ctx.request, "Files");
  const html = Buffer.from("<html><script>alert(document.domain)</script></html>");
  const up = await u.ctx.request.post("/api/files/upload", {
    headers: { "X-Requested-With": "coedit" },
    multipart: { workspace_id: ws.id, file: { name: "evil.html", mimeType: "text/html", buffer: html } },
  });
  expect(up.status(), await up.text()).toBe(201);
  const file = (await up.json()) as { id: string };
  const dl = await u.ctx.request.get(`/api/files/${file.id}/versions/1/download`);
  expect(dl.status()).toBe(200);
  const h = dl.headers();
  expect(h["content-disposition"]).toMatch(/^attachment/);
  expect(h["content-type"]).toBe("application/octet-stream");
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(Buffer.from(await dl.body()).equals(html)).toBe(true);
  await u.ctx.close();
});

test("a body over the API limit is refused with 413, not accepted", async ({ browser }) => {
  const u = await newUser(browser, "big");
  const r = await u.ctx.request.post("/api/workspaces", { headers: { "X-Requested-With": "coedit" }, data: { name: "x".repeat(2_000_000) } });
  expect([413, 422]).toContain(r.status());
  await u.ctx.close();
});
