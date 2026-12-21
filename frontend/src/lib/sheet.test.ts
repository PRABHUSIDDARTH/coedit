import { expect, test } from "vitest";
import * as Y from "yjs";
import { cellKey, SheetEngine } from "./formula";
import { addSheetChart, applyCells, applyStructure, bindSheet, createSheetHistory, deleteSheetChart, DEFAULT_COL_WIDTH, DEFAULT_ROW_HEIGHT, editSheet, readSize, readStructureInput, setColumnWidth, setRowHeight, readCharts, updateSheetChart, writeCell, type SheetChart } from "./sheet";

/** A simulated client: its own Y.Doc and formula engine, wired like the real grid. */
function client() {
  const doc = new Y.Doc();
  const cells = doc.getMap<string>("cells");
  const engine = new SheetEngine();
  let renders = 0;
  const unbind = bindSheet(cells, engine, () => renders++);
  return { doc, cells, engine, unbind, renders: () => renders };
}

type Client = ReturnType<typeof client>;

/** Deliver every client's missing updates to every other client (full mesh, any order). */
function syncAll(clients: Client[]) {
  for (const from of clients)
    for (const to of clients)
      if (from !== to) Y.applyUpdate(to.doc, Y.encodeStateAsUpdate(from.doc, Y.encodeStateVector(to.doc)));
}

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const view = (c: Client) =>
  JSON.stringify({
    raw: [...c.cells.entries()].sort(([a], [b]) => a.localeCompare(b)),
    shown: c.engine.computedRows(),
  });

test("an edit on one client recalculates formulas on the other", () => {
  const [a, b] = [client(), client()];
  writeCell(a.cells, "A1", "2");
  writeCell(a.cells, "A2", "3");
  writeCell(b.cells, "A3", "=SUM(A1:A2)");
  syncAll([a, b]);
  expect(a.engine.display("A3")).toBe("5");
  expect(b.engine.display("A3")).toBe("5");

  writeCell(b.cells, "A1", "10");
  syncAll([a, b]);
  expect(a.engine.display("A3")).toBe("13");
  expect(a.renders()).toBeGreaterThan(0);
});

test("content that existed before binding is loaded", () => {
  const doc = new Y.Doc();
  const cells = doc.getMap<string>("cells");
  cells.set("B2", "4");
  cells.set("B3", "=B2*B2");
  const engine = new SheetEngine();
  bindSheet(cells, engine, () => {});
  expect(engine.display("B3")).toBe("16");
});

test("clearing a cell removes the key for everyone", () => {
  const [a, b] = [client(), client()];
  writeCell(a.cells, "A1", "5");
  syncAll([a, b]);
  writeCell(b.cells, "A1", "");
  syncAll([a, b]);
  expect(a.cells.has("A1")).toBe(false);
  expect(a.engine.display("A1")).toBe("");
});

test("after unbinding, remote edits no longer touch the engine", () => {
  const [a, b] = [client(), client()];
  a.unbind();
  writeCell(b.cells, "A1", "5");
  syncAll([a, b]);
  expect(a.cells.get("A1")).toBe("5");
  expect(a.engine.display("A1")).toBe("");
});

test("three clients making random concurrent edits end with identical sheets", () => {
  for (const seed of [1, 2, 3, 20261115]) {
    const rand = mulberry32(seed);
    const clients = [client(), client(), client()];
    const pick = <T>(xs: T[]) => xs[Math.floor(rand() * xs.length)];
    const anyCell = () => cellKey(Math.floor(rand() * 4), Math.floor(rand() * 5)); // 20 cells: many collisions
    const inputs = [
      () => String(Math.floor(rand() * 100)),
      () => `=${anyCell()}+${anyCell()}`,
      () => `=SUM(${anyCell()}:${anyCell()})`,
      () => `=AVERAGE(A1:D5)/${anyCell()}`,
      () => "label",
      () => "",
    ];
    for (let round = 0; round < 40; round++) {
      // Everyone edits before anyone hears from the others: genuinely concurrent writes.
      for (const c of clients) {
        const edits = 1 + Math.floor(rand() * 3);
        for (let i = 0; i < edits; i++) writeCell(c.cells, anyCell(), pick(inputs)());
      }
      if (rand() < 0.6) syncAll(rand() < 0.5 ? clients : [...clients].reverse());
    }
    syncAll(clients);
    syncAll(clients);
    const views = clients.map(view);
    expect(new Set(views).size, `seed ${seed}`).toBe(1);
    expect(clients[0].cells.size, `seed ${seed}`).toBeGreaterThan(0);
  }
});

// --- undo and redo ---------------------------------------------------------------------------

function undoClient() {
  const c = client();
  const types = c.doc.getMap<string>("columnTypes");
  const history = createSheetHistory(c.cells, types);
  return { ...c, types, history };
}

test("undo and redo reverse one local edit, and formulas follow", () => {
  const a = undoClient();
  writeCell(a.cells, "A1", "2");
  writeCell(a.cells, "A2", "=A1*10");
  a.history.stopCapturing();
  writeCell(a.cells, "A1", "5");
  expect(a.engine.display("A2")).toBe("50");
  a.history.undo();
  expect(a.cells.get("A1")).toBe("2");
  expect(a.engine.display("A2")).toBe("20");
  a.history.redo();
  expect(a.engine.display("A2")).toBe("50");
});

test("undoing a clear brings the cell back", () => {
  const a = undoClient();
  writeCell(a.cells, "A1", "x");
  a.history.stopCapturing();
  writeCell(a.cells, "A1", "");
  expect(a.cells.has("A1")).toBe(false);
  a.history.undo();
  expect(a.cells.get("A1")).toBe("x");
});

test("undo only reverses your own edits, never a collaborator's", () => {
  const [a, b] = [undoClient(), undoClient()];
  writeCell(a.cells, "A1", "mine");
  a.history.stopCapturing();
  writeCell(b.cells, "B1", "theirs");
  syncAll([a, b]);
  a.history.undo();
  syncAll([a, b]);
  expect(a.cells.has("A1")).toBe(false);
  expect(a.cells.get("B1")).toBe("theirs");
  expect(b.cells.get("B1")).toBe("theirs");
  expect(b.cells.has("A1")).toBe(false);
});

test("a remote update with no origin is not undoable", () => {
  const [a, b] = [undoClient(), undoClient()];
  writeCell(b.cells, "A1", "remote");
  syncAll([a, b]);
  expect(a.history.canUndo()).toBe(false);
});

test("a column type change is one undoable step", () => {
  const a = undoClient();
  editSheet(a.doc, () => a.types.set("B", "currency"));
  a.history.undo();
  expect(a.types.has("B")).toBe(false);
});

test("writes outside editSheet, such as the import, are not undoable", () => {
  const a = undoClient();
  a.doc.transact(() => writeCell(a.cells, "A1", "imported"), "import");
  expect(a.history.canUndo()).toBe(false);
});

const chart = (over: Partial<Omit<SheetChart, "id">> = {}): Omit<SheetChart, "id"> => ({ kind: "bar", stacked: false, title: "T", legend: true, range: "A1:C4", header: true, seriesIn: "cols", ...over });
const sheetDoc = () => { const d = new Y.Doc(); return { d, cells: d.getMap<string>("cells"), types: d.getMap<string>("columnTypes"), charts: d.getArray<unknown>("charts") }; };

test("adds, reads, updates and deletes sheet charts", () => {
  const { d } = sheetDoc();
  const a = addSheetChart(d, chart())!; const b = addSheetChart(d, chart({ kind: "pie", range: "B2:C5" }))!;
  expect(readCharts(d)).toEqual([{ id: a, ...chart() }, { id: b, ...chart({ kind: "pie", range: "B2:C5" }) }]);
  updateSheetChart(d, a, { title: "New", stacked: true, range: "a1:d6" });
  expect(readCharts(d)[0]).toMatchObject({ title: "New", stacked: true, range: "A1:D6", kind: "bar" });
  updateSheetChart(d, a, { range: "nonsense", kind: "radar" as never, title: 5 as never });
  expect(readCharts(d)[0]).toMatchObject({ range: "A1:D6", kind: "bar", title: "New" });
  deleteSheetChart(d, a); expect(readCharts(d).map((c) => c.id)).toEqual([b]);
});

test("a hostile chart entry is dropped and the list is capped at 20", () => {
  const { d, charts } = sheetDoc();
  charts.push(["junk", 4, null, new Y.Map([["id", 7]]), new Y.Map<unknown>([["id", "x"], ["kind", "bar"], ["range", "ZZ99"]])]);
  expect(readCharts(d)).toEqual([]);
  for (let i = 0; i < 25; i++) addSheetChart(d, chart());
  expect(readCharts(d)).toHaveLength(20);
  expect(addSheetChart(d, chart())).toBeNull();
  expect(addSheetChart(d, chart({ range: "bad" }))).toBeNull();
});

test("two peers adding charts at once keep both", () => {
  const a = sheetDoc(), b = sheetDoc();
  addSheetChart(a.d, chart({ title: "A" })); addSheetChart(b.d, chart({ title: "B" }));
  Y.applyUpdate(b.d, Y.encodeStateAsUpdate(a.d)); Y.applyUpdate(a.d, Y.encodeStateAsUpdate(b.d));
  for (const x of [a, b]) expect(readCharts(x.d).map((c) => c.title).sort()).toEqual(["A", "B"]);
});

test("chart edits undo and redo with this client's cell edits, in order", () => {
  const { d, cells, types, charts } = sheetDoc(); const h = createSheetHistory(cells, types, charts);
  const id = addSheetChart(d, chart())!; writeCell(cells, "A1", "x"); updateSheetChart(d, id, { title: "Two" });
  h.undo(); expect(readCharts(d)[0].title).toBe("T"); expect(cells.get("A1")).toBe("x");
  h.undo(); expect(cells.has("A1")).toBe(false); expect(readCharts(d)).toHaveLength(1);
  h.undo(); expect(readCharts(d)).toHaveLength(0);
  h.redo(); expect(readCharts(d)).toHaveLength(1);
  h.redo(); h.redo(); expect(readCharts(d)[0].title).toBe("Two");
});

test("applyCells writes and clears many cells as one undo step", () => {
  const a = undoClient();
  writeCell(a.cells, "A1", "old");
  writeCell(a.cells, "B1", "gone");
  a.history.stopCapturing();
  applyCells(a.doc, a.cells, [["A1", "new"], ["A2", "=A1&\"!\""], ["C1", "   "]], ["B1"]);
  expect([a.cells.get("A1"), a.cells.get("A2"), a.cells.has("B1"), a.cells.has("C1")]).toEqual(["new", '=A1&"!"', false, false]);
  expect(a.engine.display("A2")).toBe("new!");
  a.history.undo();
  expect([a.cells.get("A1"), a.cells.has("A2"), a.cells.get("B1")]).toEqual(["old", false, "gone"]);
  expect(a.history.canUndo()).toBe(true); // the two earlier writes are still there, only this step went
});

test("two peers applying blocks at once converge", () => {
  const a = undoClient();
  const b = undoClient();
  applyCells(a.doc, a.cells, [["A1", "a"], ["B1", "a2"]]);
  applyCells(b.doc, b.cells, [["A1", "b"], ["C1", "b3"]]);
  Y.applyUpdate(a.doc, Y.encodeStateAsUpdate(b.doc));
  Y.applyUpdate(b.doc, Y.encodeStateAsUpdate(a.doc));
  expect([...a.cells.entries()].sort()).toEqual([...b.cells.entries()].sort());
  expect(a.cells.get("B1")).toBe("a2");
  expect(a.cells.get("C1")).toBe("b3");
});

// ---- rows and columns ----

import { planStructure, type StructureOp } from "./sheet-structure";

const maps = (d: Y.Doc) => ({ cells: d.getMap<string>("cells"), types: d.getMap<string>("columnTypes"), widths: d.getMap<number>("colWidths"), heights: d.getMap<number>("rowHeights"), charts: d.getArray<unknown>("charts") });
const history = (d: Y.Doc) => { const m = maps(d); return createSheetHistory(m.cells, m.types, m.charts, [m.widths, m.heights]); };
const snapshot = (d: Y.Doc) => { const m = maps(d); return JSON.stringify({ c: [...m.cells].sort(), t: [...m.types].sort(), w: [...m.widths].sort(), h: [...m.heights].sort(), ch: readCharts(d).map((x) => [x.id, x.range]) }); };
const op = (axis: "row" | "col", kind: "insert" | "delete", at: number, count = 1): StructureOp => ({ axis, kind, at, count });
const seeded = () => {
  const d = new Y.Doc();
  const m = maps(d);
  m.cells.set("A1", "1"); m.cells.set("A2", "2"); m.cells.set("A3", "=A1+A2"); m.cells.set("B3", "=SUM(A1:A2)");
  m.types.set("A", "number"); m.types.set("C", "date");
  m.widths.set("B", 200); m.widths.set("C", 90);
  m.heights.set("2", 60); m.heights.set("5", 80);
  const c1 = addSheetChart(d, { kind: "bar", stacked: false, title: "t", legend: true, range: "A1:B2", header: false, seriesIn: "cols" });
  const c2 = addSheetChart(d, { kind: "line", stacked: false, title: "u", legend: true, range: "A3:B3", header: false, seriesIn: "cols" });
  return { d, m, c1: c1!, c2: c2! };
};
const apply = (d: Y.Doc, o: StructureOp) => {
  const p = planStructure(readStructureInput(d), o);
  if ("refused" in p) throw new Error(p.refused);
  applyStructure(d, p);
  return p;
};

test("readSize accepts only finite numbers in range, else the default", () => {
  expect(readSize(150, "col")).toBe(150);
  expect(readSize(40, "col")).toBe(40);
  expect(readSize(600, "col")).toBe(600);
  expect(readSize(24, "row")).toBe(24);
  expect(readSize(400, "row")).toBe(400);
  for (const bad of [NaN, Infinity, -Infinity, -5, 0, 5, 10_000, "150", null, undefined, {}, [], true]) {
    expect(readSize(bad, "col")).toBe(DEFAULT_COL_WIDTH);
    expect(readSize(bad, "row")).toBe(DEFAULT_ROW_HEIGHT);
  }
  expect(DEFAULT_COL_WIDTH).toBe(120);
  expect(DEFAULT_ROW_HEIGHT).toBe(32);
});

test("setColumnWidth and setRowHeight clamp, clear on null, and are one undo step each", () => {
  const { d, m } = seeded();
  const h = history(d);
  setColumnWidth(d, "D", 5); expect(m.widths.get("D")).toBe(40);
  setColumnWidth(d, "D", 9000); expect(m.widths.get("D")).toBe(600);
  setColumnWidth(d, "D", 150.4); expect(m.widths.get("D")).toBe(150);
  setColumnWidth(d, "D", null); expect(m.widths.has("D")).toBe(false);
  setRowHeight(d, 0, 10); expect(m.heights.get("1")).toBe(24);
  setRowHeight(d, 0, 9000); expect(m.heights.get("1")).toBe(400);
  setRowHeight(d, 0, null); expect(m.heights.has("1")).toBe(false);
  setColumnWidth(d, "AA", 100); setColumnWidth(d, "a", 100); setRowHeight(d, 200, 100); setRowHeight(d, -1, 100); setRowHeight(d, 1.5, 100);
  expect([...m.widths.keys()].sort()).toEqual(["B", "C"]);
  expect([...m.heights.keys()].sort()).toEqual(["2", "5"]);
  setColumnWidth(d, "B", 300);
  h.undo();
  expect(m.widths.get("B")).toBe(200);
});

test("applyStructure moves everything in one step, and one undo restores it all; redo repeats it", () => {
  const { d, m, c1, c2 } = seeded();
  const h = history(d);
  const before = snapshot(d);
  const p = apply(d, op("row", "insert", 1));
  expect(m.cells.get("A1")).toBe("1");
  expect(m.cells.get("A2")).toBeUndefined();
  expect(m.cells.get("A3")).toBe("2");
  expect(m.cells.get("A4")).toBe("=A1+A3");
  expect(m.cells.get("B4")).toBe("=SUM(A1:A3)");
  expect([...m.heights].sort()).toEqual([["3", 60], ["6", 80]]);
  expect(readCharts(d).find((c) => c.id === c1)!.range).toBe("A1:B3");
  expect(readCharts(d).find((c) => c.id === c2)!.range).toBe("A4:B4");
  expect(p.offGrid).toBe(0);
  const after = snapshot(d);
  h.undo();
  expect(snapshot(d)).toBe(before);
  h.redo();
  expect(snapshot(d)).toBe(after);
});

test("a column delete moves types and widths, removes a chart wholly inside the band, and undo brings it back", () => {
  const { d, m, c1 } = seeded();
  const h = history(d);
  const before = snapshot(d);
  const p = apply(d, op("col", "delete", 0, 2));
  expect(p.charts.removed).toContain(c1);
  expect(readCharts(d).map((c) => c.id)).not.toContain(c1);
  expect([...m.types]).toEqual([["A", "date"]]);
  expect([...m.widths]).toEqual([["A", 90]]);
  expect(m.cells.get("A3")).toBeUndefined();
  h.undo();
  expect(snapshot(d)).toBe(before);
  expect(readCharts(d).map((c) => c.id)).toContain(c1);
});

test("two clients applying different plans from the same base converge, and neither throws", () => {
  const base = seeded().d;
  const a = new Y.Doc(); Y.applyUpdate(a, Y.encodeStateAsUpdate(base));
  const b = new Y.Doc(); Y.applyUpdate(b, Y.encodeStateAsUpdate(base));
  apply(a, op("row", "insert", 0, 2));
  apply(b, op("col", "delete", 1));
  Y.applyUpdate(b, Y.encodeStateAsUpdate(a, Y.encodeStateVector(b)));
  Y.applyUpdate(a, Y.encodeStateAsUpdate(b, Y.encodeStateVector(a)));
  expect(snapshot(a)).toBe(snapshot(b));
});

test("the engine follows a structure change that rewrites thousands of keys, quickly", () => {
  const c = client();
  const cells = c.cells;
  c.doc.transact(() => { for (let r = 1; r <= 190; r++) for (let col = 0; col < 26; col++) cells.set(`${String.fromCharCode(65 + col)}${r}`, col === 0 ? String(r) : `=A${r}*${col + 1}`); });
  expect(c.engine.display("B7")).toBe("14");
  const t = performance.now();
  const p = planStructure(readStructureInput(c.doc), op("row", "insert", 0, 3));
  if ("refused" in p) throw new Error(p.refused);
  applyStructure(c.doc, p);
  expect(performance.now() - t).toBeLessThan(3000);
  expect(c.engine.display("A10")).toBe("7");
  expect(c.engine.display("B10")).toBe("14");
  expect(c.engine.raw("B10")).toBe("=A10*2");
  expect(c.engine.display("B1")).toBe("");
});

test("a value in the shared cells that is not text does not stop row and column changes", () => {
  const d = new Y.Doc();
  const cells = d.getMap<string>("cells");
  cells.set("A1", "1"); cells.set("B2", 5 as unknown as string); cells.set("C3", "x");
  const p = planStructure(readStructureInput(d), { axis: "row", kind: "insert", at: 0, count: 1 });
  if ("refused" in p) throw new Error(p.refused);
  applyStructure(d, p);
  expect(cells.get("A2")).toBe("1");
  expect(cells.get("C4")).toBe("x");
});
