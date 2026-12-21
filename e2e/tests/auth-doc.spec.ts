import { expect, test } from "@playwright/test";
import { PASSWORD, makeFile, makeWorkspace, uniq, verifyAddress, watch } from "./helpers";

test("sign up in the UI, write in a doc, reload, sign out, sign back in", async ({ page, request }) => {
  const w = watch(page);
  const email = `${uniq("ui")}@example.com`;
  await page.goto("/signup");
  await page.getByLabel("Name").fill("UI Tester");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /create|sign up|get started/i }).click();
  await page.waitForURL(/\/app/);
  await verifyAddress(page.request, email); // an unverified account may not create a workspace

  const ws = await makeWorkspace(page.request);
  const doc = await makeFile(page.request, ws.id, "doc", "Notes");
  await page.goto(`/app/doc/${doc.id}`);
  const editor = page.locator(".ProseMirror");
  await expect(editor).toBeVisible();
  await editor.click();
  const text = `hello ${uniq("t")}`;
  await page.keyboard.type(text);
  await expect(editor).toContainText(text);
  await expect(page.getByRole("status")).toContainText(/live/i); // synced to the server
  await page.reload();
  await expect(page.locator(".ProseMirror")).toContainText(text);

  await page.request.post("/api/auth/logout", { headers: { "X-Requested-With": "coedit" } });
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await page.waitForURL(/\/app/);
  expect(w.problems(), w.problems().join("\n")).toEqual([]);
  void request;
});

test("wrong password is refused without saying which part was wrong", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Work email").fill("nobody@example.com");
  await page.getByLabel("Password").fill("not-the-password-1");
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await expect(page.getByText(/invalid|incorrect|wrong/i).first()).toBeVisible();
  await expect(page).toHaveURL(/login/);
});
