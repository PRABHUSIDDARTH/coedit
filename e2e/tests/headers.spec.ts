import { expect, test } from "@playwright/test";

for (const path of ["/", "/login", "/signup"]) {
  test(`security headers on ${path}`, async ({ request }) => {
    const r = await request.get(path);
    expect(r.status()).toBe(200);
    const h = r.headers();
    const csp = h["content-security-policy"] ?? "";
    expect(csp, "CSP must be enforced, not report-only").not.toBe("");
    expect(h["content-security-policy-report-only"]).toBeUndefined();
    expect(csp).toMatch(/default-src 'self'/);
    expect(csp).toMatch(/frame-ancestors 'none'/);
    expect(csp).not.toMatch(/script-src[^;]*'unsafe-eval'/);
    expect(h["x-frame-options"]).toMatch(/DENY|SAMEORIGIN/i);
    expect(h["x-content-type-options"]).toBe("nosniff");
    expect(h["referrer-policy"]).toBeTruthy();
    expect(h["permissions-policy"]).toBeTruthy();
    expect(h["x-powered-by"], "do not advertise the framework").toBeUndefined();
  });
}

test("API: unauthenticated requests are refused and mutating ones need the CSRF header", async ({ request }) => {
  expect((await request.get("/api/auth/me")).status()).toBe(401);
  expect((await request.get("/api/workspaces")).status()).toBe(401);
  const noHeader = await request.post("/api/auth/login", { data: { email: "a@example.com", password: "x".repeat(10) } });
  expect([400, 403]).toContain(noHeader.status());
  const health = await request.get("/api/health");
  expect(health.status()).toBe(200);
});

test("admin console is labelled as a preview", async ({ page }) => {
  const r = await page.goto("/admin");
  if (r?.status() === 404) return; // switched off in this build: also fine
  await expect(page.getByText(/preview/i).first()).toBeVisible();
});
