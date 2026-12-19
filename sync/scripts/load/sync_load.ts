/**
 * L2 / L3 / L4: WebSocket load against the sync service.
 *   L2 sockets:     --sockets 2000 --docs 200 --seconds 120 --edit-hz 0.1
 *   L3 hot doc:     --sockets 50 --docs 1 --seconds 60 --edit-hz 2        (50 = MAX_CONNECTIONS_PER_DOC)
 *   L4 persistence: --sockets 200 --docs 200 --seed-kb 200 --seconds 600 --edit-hz 0.2
 *                   then read Postgres write volume (pg_stat_database, WAL) over the same window.
 * One account holds every connection (one ticket per socket). Each document has one WRITER that sets
 * `lt.ts` (a timestamp) at --edit-hz; every other socket on that document records now - ts: the
 * edit-to-peer latency (same machine clock, so run the script on ONE host). Staging only.
 */
import { HocuspocusProvider } from "@hocuspocus/provider";
import * as Y from "yjs";
import { Samples, arg, ensureWorkspace, loginFromEnv, sleep, syncUrl } from "./common.ts";

const sockets = arg("sockets", 100);
const docs = arg("docs", 10);
const seconds = arg("seconds", 60);
const editHz = arg("edit-hz", 0.1);
const seedKb = arg("seed-kb", 0);
const rampPerSecond = arg("ramp", 100);

const session = await loginFromEnv();
const ws = await ensureWorkspace(session);

const fileIds: string[] = [];
for (let i = 0; i < docs; i++) {
  const f = await session.call<{ id: string }>("POST", `/workspaces/${ws.id}/files`, {
    name: `load-${Date.now()}-${i}`,
    kind: "doc",
  });
  fileIds.push(f.id);
}
console.log(`created ${docs} documents`);

const latency = new Samples();
const connectMs = new Samples();
const closes = new Map<string, number>();
let connected = 0;
let failed = 0;
let edits = 0;
const providers: HocuspocusProvider[] = [];

async function seed(fileId: string) {
  if (!seedKb) return;
  const t = await session.call<{ ticket: string; url: string }>("POST", `/files/${fileId}/ws-ticket`);
  const doc = new Y.Doc();
  let synced = false;
  const p = new HocuspocusProvider({ url: syncUrl(t.url), name: fileId, token: t.ticket, document: doc, onSynced: () => (synced = true) });
  for (let i = 0; i < 400 && !synced; i++) await sleep(25);
  if (!synced) throw new Error("seed: could not sync");
  const para = new Y.XmlElement("paragraph");
  const text = new Y.XmlText();
  para.insert(0, [text]);
  doc.getXmlFragment("default").push([para]);
  // random text: Postgres compresses repetitive text almost to nothing and would hide the write volume
  let body = "";
  while (body.length < seedKb * 1024) body += Math.random().toString(36).slice(2);
  text.insert(0, body.slice(0, seedKb * 1024));
  await sleep(2500); // let the debounced store run
  p.destroy();
}
for (const id of fileIds) await seed(id);
if (seedKb) {
  await sleep(3000);
  console.log("SEEDED: seeding done, editing starts (take your database baseline now)");
}

const stopAt = Date.now() + seconds * 1000 + (sockets / rampPerSecond) * 1000;

async function client(i: number) {
  await sleep((i / rampPerSecond) * 1000);
  const fileId = fileIds[i % docs];
  const writer = i < docs; // the first socket of each document writes
  const t0 = performance.now();
  try {
    const t = await session.call<{ ticket: string; url: string }>("POST", `/files/${fileId}/ws-ticket`);
    const doc = new Y.Doc();
    let synced = false;
    const p = new HocuspocusProvider({
      url: syncUrl(t.url),
      name: fileId,
      token: t.ticket,
      document: doc,
      onSynced: () => (synced = true),
      onClose: ({ event }) => {
        const k = String(event.code);
        closes.set(k, (closes.get(k) ?? 0) + 1);
      },
    });
    providers.push(p);
    for (let n = 0; n < 800 && !synced; n++) await sleep(25);
    if (!synced) throw new Error("no sync");
    connectMs.add(performance.now() - t0);
    connected++;
    const lt = doc.getMap<number>("lt");
    if (writer) {
      while (Date.now() < stopAt) {
        await sleep(1000 / editHz);
        lt.set("ts", Date.now());
        edits++;
      }
    } else {
      lt.observe(() => {
        const ts = lt.get("ts");
        if (ts) latency.add(Date.now() - ts);
      });
      while (Date.now() < stopAt) await sleep(500);
    }
  } catch {
    failed++;
  }
}

await Promise.all(Array.from({ length: sockets }, (_, i) => client(i)));
providers.forEach((p) => p.destroy());
console.log(`sockets: ${sockets} requested, ${connected} synced, ${failed} failed; writer edits: ${edits}`);
console.log(connectMs.line("connect+sync"));
console.log(latency.line("edit-to-peer"));
console.log("closes by code:", Object.fromEntries(closes));
const unexpected = [...closes.entries()].filter(([c]) => c === "1009" || c === "4403").reduce((a, [, n]) => a + n, 0);
const bad = failed > 0 || unexpected > 0 || latency.pct(95) > 500;
console.log(bad ? "FAIL (pass line: no failures, no 1009/4403 closes, edit-to-peer p95 < 500 ms)" : "PASS");
process.exit(bad ? 1 : 0);
