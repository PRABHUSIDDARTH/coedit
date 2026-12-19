/**
 * L1: API read mix. N virtual users each log in once, then loop: workspace list, tree, health.
 *   LOAD_EMAIL=... LOAD_PASSWORD=... ORIGIN=https://staging.example npx tsx scripts/load/l1_api.ts --users 500 --seconds 120
 * Login is rate limited per address (RATE_LIMIT_*): raise those on STAGING or the users will be refused;
 * the script reuses ONE session cookie for every user so it measures reads, not logins.
 * Never point this at production.
 */
import { Samples, arg, ensureWorkspace, loginFromEnv, sleep } from "./common.ts";

const users = arg("users", 100);
const seconds = arg("seconds", 60);
const think = arg("think-ms", 500);

const session = await loginFromEnv();
const wsId = (await ensureWorkspace(session)).id;

const lat = { tree: new Samples(), list: new Samples(), health: new Samples() };
let errors = 0;
let total = 0;
const stopAt = Date.now() + seconds * 1000;

async function timed(s: Samples, path: string) {
  const t0 = performance.now();
  try {
    const res = await session.raw("GET", path);
    await res.arrayBuffer();
    if (!res.ok) errors++;
  } catch {
    errors++;
  }
  total++;
  s.add(performance.now() - t0);
}

async function vu(i: number) {
  await sleep((i / users) * 5000); // ramp over 5 s
  while (Date.now() < stopAt) {
    await timed(lat.list, "/workspaces");
    await timed(lat.tree, `/workspaces/${wsId}/tree`);
    await timed(lat.health, "/health");
    await sleep(think * (0.5 + Math.random()));
  }
}

await Promise.all(Array.from({ length: users }, (_, i) => vu(i)));
console.log(`L1: ${users} users, ${seconds}s, ${total} requests (${(total / seconds).toFixed(0)}/s), errors=${errors}`);
for (const [k, s] of Object.entries(lat)) console.log(s.line(k));
const bad = errors > 0 || lat.tree.pct(95) > 300;
console.log(bad ? "FAIL (pass line: 0 errors, tree p95 < 300 ms)" : "PASS");
process.exit(bad ? 1 : 0);
