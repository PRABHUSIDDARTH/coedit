/** Writes backend/tests/fixtures/rag_yjs.json: Yjs states made by the real JS library, so the
 * Python decoder (backend/app/rag/extract.py) is tested against what the sync server stores.
 *   cd sync && npx tsx scripts/rag-fixtures.ts */
import { writeFileSync } from "node:fs";
import * as Y from "yjs";

function el(name: string, ...children: (Y.XmlElement | Y.XmlText)[]): Y.XmlElement {
  const node = new Y.XmlElement(name);
  node.insert(0, children);
  return node;
}

function text(...runs: [string, Record<string, object>?][]): Y.XmlText {
  const node = new Y.XmlText();
  let at = 0;
  for (const [value, marks] of runs) {
    node.insert(at, value, marks ?? {});
    at += value.length;
  }
  return node;
}

const encode = (doc: Y.Doc) => Buffer.from(Y.encodeStateAsUpdate(doc)).toString("base64");

const doc = new Y.Doc();
const fragment = doc.getXmlFragment("default");
fragment.push([el("heading", text(["Launch plan"]))]);
fragment.push([
  el(
    "paragraph",
    text(["The launch is on "], ["12 March", { bold: {} }], [". "], ["Ask legal", { comment: { id: "c1" } }], [" first. A <b>literal</b> tag & emoji 🚀."]),
  ),
]);
fragment.push([el("bulletList", el("listItem", el("paragraph", text(["Book the venue"]))), el("listItem", el("paragraph", text(["Print badges"]))))]);
fragment.push([el("table", el("tableRow", el("tableCell", el("paragraph", text(["Budget"]))), el("tableCell", el("paragraph", text(["4200 euros"])))))]);
fragment.push([el("paragraph", text(["Line one"]), el("hardBreak"), text(["Line two"]))]);
fragment.push([el("paragraph", text(["This sentence is deleted later."]))]);
fragment.delete(fragment.length - 1, 1);
doc.getArray("comments").push([
  { id: "c1", author: "Priya", authorId: "u1", text: "Legal needs two weeks.", at: "2026-01-05T10:00:00Z" },
]);

const sheet = new Y.Doc();
const cells = sheet.getMap<string>("cells");
for (const [key, value] of [["A1", "Item"], ["B1", "Cost"], ["A2", "Venue"], ["B2", "900"], ["A10", "Catering"], ["B10", "=B2*2"], ["AA2", "note"]]) cells.set(key, value);

writeFileSync(
  new URL("../../backend/tests/fixtures/rag_yjs.json", import.meta.url),
  JSON.stringify({ doc: encode(doc), sheet: encode(sheet), empty: encode(new Y.Doc()) }, null, 2) + "\n",
);
