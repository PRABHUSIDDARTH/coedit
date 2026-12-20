import { expect, test } from "@playwright/test";
import { PASSWORD, linkToken, newUser, signUp, uniq } from "./helpers";

const H = { "X-Requested-With": "coedit" };
const NEW_PASSWORD = "e2e-New-Password-456";

test("sign up, see the banner, get blocked from creating a workspace, follow the mailed link, then create one", async ({ page }) => {
  const email = `${uniq("verify")}@example.com`;
  await page.goto("/signup");
  await page.getByLabel("Name").fill("Verify Tester");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /create|sign up|get started/i }).click();
  await page.waitForURL(/\/app/);

  await expect(page.getByText(/Verify your email to create and share/)).toBeVisible();
  const blocked = await page.request.post("/api/workspaces", { headers: H, data: { name: "Too early" } });
  expect(blocked.status()).toBe(403);
  expect(await blocked.text()).toContain("Verify your email first");

  const token = await linkToken(email, "/verify");
  await page.goto(`/verify?token=${token}`);
  await expect(page.getByRole("heading", { name: "Your email is verified" })).toBeVisible();
  expect(page.url(), "the token is not left in the address bar").not.toContain("token");

  await page.goto("/app");
  await expect(page.getByText(/Verify your email to create and share/)).toHaveCount(0);
  const ok = await page.request.post("/api/workspaces", { headers: H, data: { name: "On time" } });
  expect(ok.status()).toBe(201);

  // the same link cannot be used again
  const again = await page.request.post("/api/auth/verify", { headers: H, data: { token } });
  expect(again.status()).toBe(400);
});

test("forgot password mails a link, reset works, the old session is signed out, the new password signs in", async ({ browser, page }) => {
  const { ctx, acc } = await newUser(browser, "reset");
  expect((await ctx.request.get("/api/auth/me")).status()).toBe(200);

  await page.goto("/forgot-password");
  await page.getByLabel("Email").fill(acc.email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText("If that address has an account, we've sent a link.")).toBeVisible();

  const token = await linkToken(acc.email, "/reset-password");
  await page.goto(`/reset-password?token=${token}`);
  await expect(page).toHaveURL(/\/reset-password$/); // token taken out of the address
  await page.getByLabel("New password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Change password" }).click();
  await page.waitForURL(/\/login/);

  expect((await ctx.request.get("/api/auth/me")).status(), "the session from before the reset").toBe(401);
  const old = await page.request.post("/api/auth/login", { headers: H, data: { email: acc.email, password: PASSWORD } });
  expect(old.status()).toBe(401);

  await page.getByLabel("Work email").fill(acc.email);
  await page.getByLabel("Password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await page.waitForURL(/\/app/);
  await ctx.close();
});

test("an unknown address gets the same answer and no mail", async ({ page }) => {
  const email = `${uniq("nobody")}@example.com`;
  await page.goto("/forgot-password");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText("If that address has an account, we've sent a link.")).toBeVisible();
  await page.waitForTimeout(1500); // mail goes out after the answer; give it time to (not) arrive
  const r = await fetch(`${process.env.E2E_MAIL_URL ?? "http://127.0.0.1:12526"}/messages?to=${encodeURIComponent(email)}`);
  expect(await r.json()).toEqual([]);
});

test("changing the email needs a confirmation from the new address", async ({ browser, page }) => {
  const { ctx, page: mine, acc } = await newUser(browser, "change");
  const next = `${uniq("moved")}@example.com`;

  await mine.goto("/app/settings");
  await mine.getByLabel("New email").fill(next);
  await mine.getByLabel("Your password").fill(PASSWORD);
  await mine.getByRole("button", { name: "Change email" }).click();
  await expect(mine.getByText(/Your email stays the same until you open it/)).toBeVisible();
  const me = await (await ctx.request.get("/api/auth/me")).json();
  expect(me.email, "nothing changes before the link is opened").toBe(acc.email);

  const token = await linkToken(next, "/confirm-email");
  await page.goto(`/confirm-email?token=${token}`);
  await expect(page.getByRole("heading", { name: /Your email address is changed/ })).toBeVisible();

  expect((await ctx.request.get("/api/auth/me")).status(), "the old session ends").toBe(401);
  expect((await page.request.post("/api/auth/login", { headers: H, data: { email: acc.email, password: PASSWORD } })).status()).toBe(401);
  expect((await page.request.post("/api/auth/login", { headers: H, data: { email: next, password: PASSWORD } })).status()).toBe(200);
  await ctx.close();
});

test("a reset link cannot be used twice", async ({ page, request }) => {
  const acc = await signUp(request, "twice");
  const forgot = await request.post("/api/auth/password/forgot", { headers: H, data: { email: acc.email } });
  expect(forgot.status()).toBe(202);
  const token = await linkToken(acc.email, "/reset-password");

  await page.goto(`/reset-password?token=${token}`);
  await page.getByLabel("New password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Change password" }).click();
  await page.waitForURL(/\/login/);

  await page.goto(`/reset-password?token=${token}`);
  await page.getByLabel("New password").fill("e2e-Another-Password-789");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.locator("form").getByRole("alert")).toContainText(/invalid or has expired/);
  const login = await request.post("/api/auth/login", { headers: H, data: { email: acc.email, password: NEW_PASSWORD } });
  expect(login.status(), "still the first new password").toBe(200);
});
