/** Shared helpers for the load scripts (docs/SCALE_AUDIT.md, tests L1-L4). */

export const ORIGIN = process.env.ORIGIN ?? "http://localhost:5173";
/** The API says "/sync" (a path); Next cannot proxy WebSockets, so go to the sync server directly. */
export const syncUrl = (u: string) =>
  /^[a-z][a-z0-9+.-]*:/i.test(u) ? u : (process.env.SYNC_URL ?? "ws://localhost:1234");

export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class Session {
  cookie = "";
  constructor(private origin = ORIGIN) {}
  async raw(method: string, path: string, body?: unknown): Promise<Response> {
    const res = await fetch(`${this.origin}/api${path}`, {
      method,
      headers: { "X-Requested-With": "coedit", "Content-Type": "application/json", Cookie: this.cookie },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const setCookie = res.headers.getSetCookie()[0];
    if (setCookie) this.cookie = setCookie.split(";")[0];
    return res;
  }
  async call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const res = await this.raw(method, path, body);
    if (!res.ok) throw new Error(`${method} ${path} -> ${res.status}`);
    return (res.status === 204 ? undefined : await res.json()) as T;
  }
}

/** One account for the whole run: LOAD_EMAIL / LOAD_PASSWORD, registered first if LOAD_REGISTER=1. */
export async function loginFromEnv(): Promise<Session> {
  const email = process.env.LOAD_EMAIL;
  const password = process.env.LOAD_PASSWORD;
  if (!email || !password) throw new Error("set LOAD_EMAIL and LOAD_PASSWORD (a throwaway account on the STAGING stack)");
  const s = new Session();
  if (process.env.LOAD_REGISTER === "1") {
    await s.raw("POST", "/auth/register", { email, password, display_name: "Load test" });
  }
  await s.call("POST", "/auth/login", { email, password });
  return s;
}

export class Samples {
  v: number[] = [];
  add(x: number) {
    this.v.push(x);
  }
  pct(p: number): number {
    if (!this.v.length) return NaN;
    const s = [...this.v].sort((a, b) => a - b);
    return s[Math.min(s.length - 1, Math.floor((p / 100) * s.length))];
  }
  line(name: string): string {
    return `${name}: n=${this.v.length} p50=${this.pct(50).toFixed(0)}ms p95=${this.pct(95).toFixed(0)}ms p99=${this.pct(99).toFixed(0)}ms max=${this.pct(100).toFixed(0)}ms`;
  }
}

export function arg(name: string, fallback: number): number {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? Number(process.argv[i + 1]) : fallback;
}
export const flag = (name: string) => process.argv.includes(`--${name}`);

/** The account's first workspace; creates "Load test" if it has none. */
export async function ensureWorkspace(s: Session): Promise<{ id: string }> {
  const list = await s.call<{ id: string }[]>("GET", "/workspaces");
  return list[0] ?? (await s.call<{ id: string }>("POST", "/workspaces", { name: "Load test" }));
}
