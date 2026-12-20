import { expect, type APIRequestContext, type Browser, type BrowserContext, type Page } from "@playwright/test";

export const BASE = process.env.E2E_BASE_URL ?? "http://127.0.0.1:15173";
const H = { "X-Requested-With": "coedit" };

let n = 0;
export const uniq = (p: string) => `${p}-${Date.now().toString(36)}${n++}`;
export const PASSWORD = "e2e-Password-123";

export interface Account { email: string; name: string }

export interface Mail { to: string; subject: string; text: string }
const SINK = process.env.E2E_MAIL_URL ?? "http://127.0.0.1:12526";

/** Every message the API has mailed to `to` (the stack's mail sink keeps them in memory). */
export async function mailsFor(to: string): Promise<Mail[]> {
  const r = await fetch(`${SINK}/messages?to=${encodeURIComponent(to)}`);
  expect(r.status, "the mail sink answers").toBe(200);
  return (await r.json()) as Mail[];
}

/** Waits for the `nth` (1-based) mail to `to` that carries a link to `path`, and returns its token. */
export async function linkToken(to: string, path: string, nth = 1): Promise<string> {
  const carrying = async () => (await mailsFor(to)).filter((m) => m.text.includes(`${path}?token=`));
  await expect.poll(async () => (await carrying()).length, { message: `mail to ${to} with a ${path} link`, timeout: 20_000 }).toBeGreaterThanOrEqual(nth);
  const mail = (await carrying())[nth - 1];
  const token = new RegExp(`${path}\\?token=([A-Za-z0-9_-]+)`).exec(mail.text)?.[1];
  expect(token, `a token in the mail to ${to}`).toBeTruthy();
  return token as string;
}

/** Sign up through the API on `request`'s own cookie jar, leaving the address unverified. */
export async function signUp(request: APIRequestContext, label: string): Promise<Account> {
  const acc = { email: `${uniq(label)}@example.com`, name: label };
  const r = await request.post("/api/auth/register", { headers: H, data: { email: acc.email, password: PASSWORD, display_name: acc.name } });
  expect(r.status(), await r.text()).toBe(201);
  return acc;
}

/** Opens the verification link from the mail sink, as the person would. */
export async function verifyAddress(request: APIRequestContext, email: string): Promise<void> {
  const token = await linkToken(email, "/verify");
  const r = await request.post("/api/auth/verify", { headers: H, data: { token } });
  expect(r.status(), await r.text()).toBe(204);
}

/** Sign up through the API and verify the address, so the account may create and share. */
export async function register(request: APIRequestContext, label: string): Promise<Account> {
  const acc = await signUp(request, label);
  await verifyAddress(request, acc.email);
  return acc;
}

export async function newUser(browser: Browser, label: string): Promise<{ ctx: BrowserContext; page: Page; acc: Account }> {
  const ctx = await browser.newContext({ baseURL: BASE });
  const acc = await register(ctx.request, label);
  return { ctx, page: await ctx.newPage(), acc };
}

export async function post<T>(request: APIRequestContext, path: string, data: unknown, status = 201): Promise<T> {
  const r = await request.post(path, { headers: H, data: data as object });
  expect(r.status(), `${path}: ${await r.text()}`).toBe(status);
  return (await r.json()) as T;
}

export const makeWorkspace = (request: APIRequestContext, name = "E2E") => post<{ id: string }>(request, "/api/workspaces", { name });
export const makeFile = (request: APIRequestContext, ws: string, kind: "doc" | "sheet" | "slides" | "canvas", name: string = kind) =>
  post<{ id: string }>(request, `/api/workspaces/${ws}/files`, { name, kind });
export const addMember = (request: APIRequestContext, ws: string, email: string, role: "viewer" | "editor") =>
  post(request, `/api/workspaces/${ws}/members`, { email, role });

/**
 * Records what a real user would see go wrong: uncaught errors, console errors and Content
 * Security Policy violations. Call `problems()` at the end of a test and expect it to be empty.
 */
export function watch(page: Page): { problems: () => string[] } {
  const seen: string[] = [];
  page.on("pageerror", (e) => seen.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") seen.push(`console: ${m.text()}`); });
  page.on("requestfailed", (r) => {
    const f = r.failure()?.errorText ?? "";
    if (!/ERR_ABORTED/.test(f)) seen.push(`requestfailed: ${r.method()} ${r.url()} ${f}`);
  });
  void page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => console.error(`CSP violation: ${e.violatedDirective} ${e.blockedURI}`));
  });
  return { problems: () => seen };
}
