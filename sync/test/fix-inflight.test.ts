// Fix mistakes with two people in one document: the real sync server, two real clients, the real
// server matcher (Python) and the editor's text rules (frontend/src/lib/fix-anchor.ts).
// The model's reply is canned. There is no browser here, so the TipTap editor itself is not
// exercised: the collaboration extension needs one. frontend/src/lib/fix.test.ts covers that
// editor's accept path without collaboration.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { after, afterEach, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import type { Server } from "@hocuspocus/server";
import type pg from "pg";
import * as Y from "yjs";
import { captureAnchor, reanchor, staleReply, type Anchor } from "../../frontend/src/lib/fix-anchor.ts";
import { createServer } from "../src/server.ts";
import { closeClients, connected, DATABASE_URL, prepareDatabase, SECRET, seedFile, waitFor, type Client } from "./helpers.ts";

let pool: pg.Pool;
let server: Server;
before(async () => {
  pool = await prepareDatabase();
  server = createServer({ port: 0, ticketSecret: SECRET, databaseUrl: DATABASE_URL, debounce: 40, stopOnSignals: false });
  await server.listen();
});
afterEach(closeClients);
after(async () => {
  closeClients();
  await server.destroy();
  await pool.end();
});

// the document as the editor stores it: an XML fragment "default" of paragraphs
const blocks = (doc: Y.Doc) => doc.getXmlFragment("default");
const paragraph = (doc: Y.Doc, i: number) => (blocks(doc).get(i) as Y.XmlElement).get(0) as Y.XmlText;
const textOf = (doc: Y.Doc) => blocks(doc).toArray().map((_, i) => paragraph(doc, i).toString()).join("\n");
function write(doc: Y.Doc, lines: string[]) {
  doc.transact(() => lines.forEach((line) => {
    const element = new Y.XmlElement("paragraph");
    element.insert(0, [new Y.XmlText(line)]);
    blocks(doc).push([element]);
  }));
}

interface Placed { original: string; replacement: string; status: string; position: { start: number; end: number } | null }
/** What the API does with a model reply: the real Python matcher. */
function serverPlaces(sent: string, changes: { original: string; replacement: string; location: string }[]): Placed[] {
  const script = "import json,sys; from app.council import fix; d=json.load(sys.stdin); print(json.dumps(fix.place(d['t'], d['t'], [c | {'reason': 'r'} for c in d['c']])))";
  const out = execFileSync("uv", ["run", "python", "-c", script], { cwd: fileURLToPath(new URL("../../backend", import.meta.url)), input: JSON.stringify({ t: sent, c: changes }) });
  return JSON.parse(out.toString()) as Placed[];
}

/** Apply one suggestion to a replica, by the same rule the editor uses. */
function accept(doc: Y.Doc, change: Placed, anchor: Anchor): "applied" | "gone" | "unclear" {
  const found = reanchor(textOf(doc), change.original, anchor);
  if (!found.ok) return found.why;
  let offset = found.start;
  for (let i = 0; i < blocks(doc).length; i++) {
    const line = paragraph(doc, i);
    if (offset + change.original.length <= line.length) {
      doc.transact(() => {
        line.delete(offset, change.original.length);
        line.insert(offset, change.replacement);
      });
      return "applied";
    }
    offset -= line.length + 1;
  }
  return "gone";
}

const LINES = ["Members can recieve a key from the office.", "Each of the spare chairs are stacked by the door."];
const REPLY = [
  { original: "recieve", replacement: "receive", location: "sentence 1" },
  { original: "are", replacement: "is", location: "sentence 2" },
];

async function twoPeople(): Promise<[Client, Client]> {
  const fileId = await seedFile(pool);
  const a = await connected(server, fileId, "editor");
  const b = await connected(server, fileId, "editor");
  write(a.doc, LINES);
  await waitFor(() => textOf(b.doc) === LINES.join("\n"), "the text to reach the second client");
  return [a, b];
}
const same = (a: Client, b: Client, what: string) => waitFor(() => textOf(a.doc) === textOf(b.doc), what);

test("the other person types while the check is in flight: the late reply is dropped", async () => {
  const [a, b] = await twoPeople();
  const sent = textOf(a.doc); // A asks for a check
  paragraph(b.doc, 0).insert(0, "Note: "); // B types before the reply arrives
  await waitFor(() => textOf(a.doc).startsWith("Note: "), "B's typing to reach A");
  assert.equal(serverPlaces(sent, REPLY).length, 2); // the server still answers about what it was sent
  assert.match(staleReply(sent, textOf(a.doc)) ?? "", /changed while it was being checked/);
  await same(a, b, "convergence");
  assert.equal(textOf(b.doc), `Note: ${sent}`); // nothing was applied
});

test("the other person types after the reply: accepting re-anchors and reaches both", async () => {
  const [a, b] = await twoPeople();
  const sent = textOf(a.doc);
  const changes = serverPlaces(sent, REPLY);
  assert.deepEqual(changes.map((c) => c.status), ["ok", "ok"]); // "are" despite "spare"
  assert.equal(staleReply(sent, textOf(a.doc)), null);
  const anchors = changes.map((c) => captureAnchor(sent, c.position!.start, c.position!.end));
  paragraph(b.doc, 0).insert(0, "From B. ");
  paragraph(b.doc, 1).insert(paragraph(b.doc, 1).length, " Thanks.");
  await waitFor(() => textOf(a.doc).endsWith("Thanks."), "B's typing to reach A");
  assert.equal(accept(a.doc, changes[0], anchors[0]), "applied");
  assert.equal(accept(a.doc, changes[1], anchors[1]), "applied");
  await same(a, b, "A's accepted changes to reach B");
  assert.equal(textOf(b.doc), "From B. Members can receive a key from the office.\nEach of the spare chairs is stacked by the door. Thanks.");
});

test("the other person deletes or duplicates the words: refused, or the right one", async () => {
  const [a, b] = await twoPeople();
  const sent = textOf(a.doc);
  const changes = serverPlaces(sent, REPLY);
  const anchors = changes.map((c) => captureAnchor(sent, c.position!.start, c.position!.end));
  paragraph(b.doc, 0).delete(sent.indexOf("recieve"), "recieve".length);
  paragraph(b.doc, 1).insert(paragraph(b.doc, 1).length, " We are here.");
  await waitFor(() => textOf(a.doc).endsWith("We are here."), "B's typing to reach A");
  const before = textOf(a.doc);
  assert.equal(accept(a.doc, changes[0], anchors[0]), "gone");
  assert.equal(textOf(a.doc), before);
  assert.equal(accept(a.doc, changes[1], anchors[1]), "applied"); // not B's new "are"
  await same(a, b, "convergence");
  assert.equal(textOf(b.doc).split("\n")[1], "Each of the spare chairs is stacked by the door. We are here.");
});

test("an accept and the other person's typing at the same moment both survive", async () => {
  const [a, b] = await twoPeople();
  const sent = textOf(a.doc);
  const [change] = serverPlaces(sent, [REPLY[0]]);
  assert.equal(accept(a.doc, change, captureAnchor(sent, change.position!.start, change.position!.end)), "applied");
  paragraph(b.doc, 0).insert(paragraph(b.doc, 0).length, " Today."); // before A's change arrives
  await waitFor(() => textOf(a.doc) === textOf(b.doc) && textOf(a.doc).includes("Today."), "both edits on both sides");
  assert.equal(textOf(a.doc).split("\n")[0], "Members can receive a key from the office. Today.");
});
