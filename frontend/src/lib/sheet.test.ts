import { expect, test } from "vitest";
import * as Y from "yjs";
import { cellKey, SheetEngine } from "./formula";
import { addSheetChart, applyCells, bindSheet, createSheetHistory, deleteSheetChart, editSheet, readCharts, updateSheetChart, writeCell, type SheetChart } from "./sheet";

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
