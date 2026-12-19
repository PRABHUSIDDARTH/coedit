import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { after, afterEach, before, test } from "node:test";
import type { Server } from "@hocuspocus/server";
import type pg from "pg";
import { createServer } from "../src/server.ts";
import { closeClients, connected, DATABASE_URL, prepareDatabase, SECRET, seedFile, ticket, waitFor, connect } from "./helpers.ts";

let pool: pg.Pool;
let server: Server;
let metricsUrl: string;

const scrape = async (headers: Record<string, string> = {}) => fetch(metricsUrl, { headers });
const sample = (text: string, name: string) => {
  const line = text.split("\n").find((l) => l.startsWith(name + " ") || l.startsWith(name + "{"));
  return line === undefined ? undefined : Number(line.split(" ").pop());
};

before(async () => {
  pool = await prepareDatabase();
  server = createServer({
    port: 0,
    ticketSecret: SECRET,
    databaseUrl: DATABASE_URL,
    debounce: 40,
    stopOnSignals: false,
    metricsPort: 0,
    metricsToken: "scrape-token",
  });
  await server.listen();
  metricsUrl = `http://127.0.0.1:${(server as Server & { metricsPort: number }).metricsPort}/metrics`;
});
afterEach(closeClients);
after(async () => {
  closeClients();
  await server.destroy();
  await pool.end();
});

test("metrics need the bearer token and live on their own port", async () => {
  assert.equal((await scrape()).status, 401);
  assert.equal((await scrape({ authorization: "Bearer nope" })).status, 401);
  assert.equal((await scrape({ authorization: "Bearer scrape-token" })).status, 200);
  assert.equal((await fetch(metricsUrl.replace("/metrics", "/other"), { headers: { authorization: "Bearer scrape-token" } })).status, 404);
});

test("connections, flushes and auth failures are counted", async () => {
  const auth = { authorization: "Bearer scrape-token" };
  const before = await (await scrape(auth)).text();
  const fileId = await seedFile(pool);
  const c = await connected(server, fileId, "editor");
  c.doc.getText("t").insert(0, "hello");
  await waitFor(
    async () => {
      const text = await (await scrape(auth)).text();
      return (sample(text, "coedit_sync_flush_duration_seconds_count") ?? 0) > (sample(before, "coedit_sync_flush_duration_seconds_count") ?? 0);
    },
    "a flush to be counted",
  );
  const during = await (await scrape(auth)).text();
  assert.ok((sample(during, "coedit_sync_connections") ?? 0) >= 1);
  assert.ok((sample(during, "coedit_sync_documents") ?? 0) >= 1);

  const doc = randomUUID();
  const bad = connect(server, doc, ticket(doc, "editor", { secret: "wrong-secret-0123456789abcdefghijk" }));
  await waitFor(() => bad.status() === "rejected", "a rejected connection");
  const after = await (await scrape(auth)).text();
  assert.ok((sample(after, "coedit_sync_auth_failures_total") ?? 0) >= 1);
  assert.ok(!after.includes(fileId), "a document id is never a label value");
});
