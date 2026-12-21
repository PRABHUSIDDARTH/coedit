// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { addSheetChart } from "@/lib/sheet";
import { SHEET_MIME } from "@/lib/sheet-clipboard";
import SheetEditor from "./sheet-editor";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc, readOnly: false }));
const fmt = vi.hoisted(() => ({ calls: 0 }));
const aw = vi.hoisted(() => ({ fields: [] as [string, unknown][], states: new Map<number, Record<string, unknown>>(), handlers: new Set<() => void>() }));
const toasts = vi.hoisted(() => ({ error: vi.fn(), warning: vi.fn(), success: vi.fn(), info: vi.fn() }));
vi.mock("sonner", () => ({ toast: toasts }));
vi.mock("./format", async (importOriginal) => {
  const m = await importOriginal<typeof import("./format")>();
  return { ...m, formatCell: (...a: Parameters<typeof m.formatCell>) => { fmt.calls++; return m.formatCell(...a); } };
});
vi.mock("@/lib/collab/session", () => ({
  useCollab: () => ({ session: { fileId: "f1", doc: box.doc, provider: { awareness: { clientID: 1, setLocalStateField: vi.fn(), getStates: () => aw.states, on: (_: string, f: () => void) => aw.handlers.add(f), off: (_: string, f: () => void) => aw.handlers.delete(f) }, setAwarenessField: (k: string, v: unknown) => aw.fields.push([k, v]) }, readOnly: box.readOnly }, synced: true, status: "connected", error: null }),
}));
vi.mock("@/lib/collab/awareness", () => ({ usePeers: () => [] }));
vi.mock("@/api/auth", () => ({ useMe: () => ({ data: { id: "u1", display_name: "T" } }) }));
vi.mock("@/hooks/use-page-meta", () => ({ usePageMeta: () => {} }));

let root: Root;
const mount = async () => { const h = document.createElement("div"); document.body.append(h); root = createRoot(h); await act(async () => root.render(createElement(SheetEditor, { file: { id: "f1", name: "S", kind: "sheet" } as never }))); };
beforeEach(() => { box.doc = new Y.Doc(); box.readOnly = false; aw.fields = []; aw.states = new Map(); aw.handlers.clear(); Object.values(toasts).forEach((f) => f.mockClear()); });
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

it("opens the Charts strip by itself when the sheet already has charts, so a collaborator's charts are seen", async () => {
  addSheetChart(box.doc, { kind: "bar", stacked: false, title: "", legend: true, range: "A1:B2", header: true, seriesIn: "cols" });
  await mount();
  expect(document.querySelector('section[aria-label="Charts"]')).not.toBeNull();
});
it("leaves it closed when there are none", async () => {
  await mount();
  expect(document.querySelector('section[aria-label="Charts"]')).toBeNull();
});

// ---- block selection ----
const tdAt = (key: string) => {
  const col = key.charCodeAt(0) - 65; const row = Number(key.slice(1)) - 1;
  return document.querySelectorAll("tbody tr")[row].querySelectorAll("td")[col] as HTMLElement;
};
const label = () => document.querySelector('[aria-label="Selected cell"]')!.textContent;
const grid = () => document.querySelector('[role="grid"]') as HTMLElement;
const selectedCount = () => document.querySelectorAll('td[aria-selected="true"]').length;
const mouse = (el: Element | Window, type: string, init: MouseEventInit = {}) => act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, ...init })); });
const press = (key: string, init: KeyboardEventInit = {}) => act(async () => { grid().dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init })); });
const down = (key: string, init: MouseEventInit = {}) => mouse(tdAt(key), "mousedown", init);
const over = (key: string) => mouse(tdAt(key), "mouseover");
const seed = (entries: Record<string, string>) => { const m = box.doc.getMap<string>("cells"); for (const [k, v] of Object.entries(entries)) m.set(k, v); };

it("drags out a block and labels it", async () => {
  await mount();
  await down("B2"); await over("C3"); await over("D4"); await mouse(window, "mouseup");
  expect(label()).toBe("B2:D4");
  expect(selectedCount()).toBe(9);
});
it("extends with shift+click and shift+arrows, and collapses on a plain arrow or Escape", async () => {
  await mount();
  await down("A1"); await down("C3", { shiftKey: true });
  expect(label()).toBe("A1:C3");
  await press("ArrowDown");
  expect(label()).toBe("A2");
  await press("ArrowRight", { shiftKey: true }); await press("ArrowDown", { shiftKey: true });
  expect(label()).toBe("A2:B3");
  await press("Escape");
  expect(label()).toBe("A2");
});
it("Shift+Tab still moves left, not extends", async () => {
  await mount();
  await down("B1");
  await press("Tab", { shiftKey: true });
  expect(label()).toBe("A1");
});
it("typing with a block selected edits the anchor cell and collapses the block", async () => {
  await mount();
  await down("B2"); await over("C3");
  await press("x");
  expect(document.querySelector('input[aria-label="Edit B2"]')).not.toBeNull();
  expect(label()).toBe("B2");
});
it("Delete clears the whole block as one undo step", async () => {
  seed({ A1: "1", B1: "2", A2: "3", B2: "4", C3: "keep" });
  await mount();
  await down("A1"); await over("B2");
  await press("Delete");
  const cells = box.doc.getMap<string>("cells");
  expect([...cells.keys()]).toEqual(["C3"]);
  await press("z", { ctrlKey: true });
  expect([...cells.keys()].sort()).toEqual(["A1", "A2", "B1", "B2", "C3"]);
});
it("a viewer can select a block but Delete clears nothing", async () => {
  box.readOnly = true;
  seed({ A1: "1", B1: "2" });
  await mount();
  await down("A1"); await over("B1");
  expect(label()).toBe("A1:B1");
  await press("Delete");
  expect(box.doc.getMap<string>("cells").size).toBe(2);
});
it("a mouse-up anywhere ends the drag", async () => {
  await mount();
  await down("A1"); await over("C3");
  await mouse(window, "mouseup");
  await over("D4");
  expect(label()).toBe("A1:C3");
});
it("moving the end of a block re-renders only the cells that changed", async () => {
  await mount();
  await down("A1");
  fmt.calls = 0;
  await over("B2");
  expect(fmt.calls).toBeGreaterThan(0);
  expect(fmt.calls).toBeLessThanOrEqual(8);
});

// ---- copy, cut, paste, Ctrl+D / Ctrl+R ----
const clip = (init: Record<string, string> = {}) => {
  const data: Record<string, string> = { ...init };
  return { data, setData: (t: string, v: string) => { data[t] = v; }, getData: (t: string) => data[t] ?? "" };
};
const fire = async (type: "copy" | "cut" | "paste", dt: ReturnType<typeof clip>, target: Element = grid()) => {
  const ev = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(ev, "clipboardData", { value: dt });
  await act(async () => { target.dispatchEvent(ev); });
  return ev.defaultPrevented;
};
const cellsMap = () => box.doc.getMap<string>("cells");
const dump = () => Object.fromEntries([...cellsMap().entries()].sort());
const toastText = () => [...toasts.error.mock.calls, ...toasts.warning.mock.calls, ...toasts.info.mock.calls].map((c) => String(c[0])).join(" | ");

it("copy writes plain tab-separated computed values and our own raw block", async () => {
  seed({ A1: "2", B1: "=A1*5", A2: "x" });
  await mount();
  await down("A1"); await over("B2");
  const dt = clip();
  expect(await fire("copy", dt)).toBe(true);
  expect(dt.data["text/plain"]).toBe("2\t10\nx\t");
  const payload = JSON.parse(dt.data[SHEET_MIME]);
  expect(payload).toMatchObject({ version: 1, fileId: "f1", origin: { c0: 0, r0: 0 }, rows: [["2", "=A1*5"], ["x", ""]] });
});
it("leaves copy and paste inside the cell editor and the formula bar to the browser", async () => {
  seed({ A1: "2" });
  await mount();
  await down("A1"); await press("F2");
  const inCell = clip();
  expect(await fire("copy", inCell, document.querySelector('input[aria-label="Edit A1"]')!)).toBe(false);
  expect(inCell.data).toEqual({});
  const inBar = clip({ "text/plain": "9" });
  expect(await fire("paste", inBar, document.querySelector('input[aria-label="Formula bar"]')!)).toBe(false);
  expect(dump()).toEqual({ A1: "2" });
});
it("pastes a copied block elsewhere with its formulas shifted, as one undo step", async () => {
  seed({ B2: "=A2+1", C2: "7" });
  await mount();
  await down("B2"); await over("C2");
  const dt = clip();
  await fire("copy", dt);
  await down("D5");
  await fire("paste", dt);
  expect(dump()).toMatchObject({ D5: "=C5+1", E5: "7", B2: "=A2+1" });
  await press("z", { ctrlKey: true });
  expect(Object.keys(dump()).sort()).toEqual(["B2", "C2"]);
});
it("pastes Excel-style text, and repeats one value over a selected block", async () => {
  await mount();
  await down("A1");
  await fire("paste", clip({ "text/plain": "1\t=1+1\r\n3\t4\r\n" }));
  expect(dump()).toEqual({ A1: "1", B1: "=1+1", A2: "3", B2: "4" });
  await down("D1"); await over("E2");
  await fire("paste", clip({ "text/plain": "9" }));
  expect(dump()).toMatchObject({ D1: "9", E1: "9", D2: "9", E2: "9" });
});
it("cut then paste moves the block in one undo step, and a second copy cancels the pending clear", async () => {
  seed({ A1: "1", A2: "2" });
  await mount();
  await down("A1"); await over("A2");
  const dt = clip();
  await fire("cut", dt);
  expect(dump()).toEqual({ A1: "1", A2: "2" });
  expect(tdAt("A1").hasAttribute("data-cut")).toBe(true);
  await down("C1");
  await fire("paste", dt);
  expect(dump()).toEqual({ C1: "1", C2: "2" });
  expect(document.querySelector("td[data-cut]")).toBeNull();
  await press("z", { ctrlKey: true });
  expect(dump()).toEqual({ A1: "1", A2: "2" });
  // cancel: cut, then copy something else
  await down("A1"); await over("A2");
  const cutClip = clip();
  await fire("cut", cutClip);
  await fire("copy", clip());
  expect(document.querySelector("td[data-cut]")).toBeNull();
  await down("C1");
  await fire("paste", cutClip);
  expect(dump()).toMatchObject({ A1: "1", A2: "2", C1: "1", C2: "2" });
});
it("a cut keeps its formulas pointing where they pointed, and references to cells that moved with it follow", async () => {
  seed({ A1: "=B1*2", B1: "5", D1: "1", E1: "=D1*2" });
  await mount();
  await down("A1");
  const one = clip();
  await fire("cut", one);
  await down("A5");
  await fire("paste", one);
  expect(dump()).toMatchObject({ A5: "=B1*2", B1: "5" });
  expect(dump().A1).toBeUndefined();
  await down("D1"); await over("E1");
  const two = clip();
  await fire("cut", two);
  await down("D4");
  await fire("paste", two);
  expect(dump()).toMatchObject({ D4: "1", E4: "=D4*2" });
});
it("editing a cell in a pending cut cancels the cut, so the old value never overwrites the new one", async () => {
  seed({ A1: "old" });
  await mount();
  await down("A1");
  const dt = clip();
  await fire("cut", dt);
  expect(document.querySelector("td[data-cut]")).not.toBeNull();
  await act(async () => { cellsMap().set("A1", "new"); });
  expect(document.querySelector("td[data-cut]")).toBeNull();
  await down("C1");
  await fire("paste", dt);
  expect(dump()).toMatchObject({ A1: "new", C1: "old" });
});
it("a cut is not cancelled by an edit elsewhere", async () => {
  seed({ A1: "1" });
  await mount();
  await down("A1");
  await fire("cut", clip());
  await act(async () => { cellsMap().set("B9", "x"); });
  expect(document.querySelector("td[data-cut]")).not.toBeNull();
});
it("Escape clears the cut mark", async () => {
  seed({ A1: "1" });
  await mount();
  await down("A1");
  await fire("cut", clip());
  expect(document.querySelector("td[data-cut]")).not.toBeNull();
  await press("Escape");
  expect(document.querySelector("td[data-cut]")).toBeNull();
});
it("a viewer can copy but cut, paste and Ctrl+D change nothing", async () => {
  box.readOnly = true;
  seed({ A1: "1", A2: "" });
  await mount();
  await down("A1");
  const dt = clip();
  expect(await fire("copy", dt)).toBe(true);
  expect(dt.data["text/plain"]).toBe("1");
  await fire("cut", clip());
  expect(document.querySelector("td[data-cut]")).toBeNull();
  await down("B1");
  await fire("paste", dt);
  await down("A2"); await press("d", { ctrlKey: true });
  expect(dump()).toEqual({ A1: "1", A2: "" });
});
it("Ctrl+D copies the cell above, or the top row of a block; Ctrl+R mirrors it", async () => {
  seed({ A1: "=B1+1", B1: "5", A5: "r", B5: "=A5" });
  await mount();
  await down("A2"); await press("d", { ctrlKey: true });
  expect(dump().A2).toBe("=B2+1");
  await down("A1"); await over("A3");
  await press("d", { ctrlKey: true });
  expect(dump()).toMatchObject({ A1: "=B1+1", A2: "=B2+1", A3: "=B3+1" });
  await down("C5"); await press("r", { ctrlKey: true });
  expect(dump().C5).toBe("=B5");
  await down("A5"); await over("B5");
  await press("r", { ctrlKey: true });
  expect(dump()).toMatchObject({ A5: "r", B5: "r" });
});
it("Ctrl+D is ignored with Alt, in a field, and Cmd+R is left to the browser", async () => {
  seed({ A1: "1" });
  await mount();
  await down("A2");
  await press("d", { ctrlKey: true, altKey: true });
  expect(dump()).toEqual({ A1: "1" });
  const ev = new KeyboardEvent("keydown", { key: "r", metaKey: true, bubbles: true, cancelable: true });
  await act(async () => { grid().dispatchEvent(ev); });
  expect(ev.defaultPrevented).toBe(false);
});
it("toasts when a paste does not fit or breaks references", async () => {
  await mount();
  await down("Z1");
  await fire("paste", clip({ "text/plain": "a\tb\nc\td" }));
  expect(toastText()).toMatch(/2 cells/);
  const m = cellsMap();
  m.set("B20", "=A19"); // copying B20 to A1 pushes A19 off the top
  await down("B20");
  const dt = clip();
  await fire("copy", dt);
  await down("A1");
  await fire("paste", dt);
  expect(toastText()).toMatch(/#REF!/);
});

// ---- fill handle ----
const handle = () => document.querySelector('[aria-label="Fill handle"]');
const dragHandle = async (...path: string[]) => {
  await mouse(handle()!, "mousedown");
  for (const key of path) await over(key);
  await mouse(window, "mouseup");
};

it("dragging the fill handle continues a series down, as one undo step", async () => {
  seed({ A1: "1", A2: "2" });
  await mount();
  await down("A1"); await over("A2");
  await dragHandle("A3", "A4", "A5");
  expect(dump()).toEqual({ A1: "1", A2: "2", A3: "3", A4: "4", A5: "5" });
  expect(label()).toBe("A1:A5");
  await press("z", { ctrlKey: true });
  expect(dump()).toEqual({ A1: "1", A2: "2" });
});
it("shifts formulas down a fill", async () => {
  seed({ A1: "=B1", B1: "5" });
  await mount();
  await down("A1");
  await dragHandle("A2", "A3");
  expect(dump()).toMatchObject({ A2: "=B2", A3: "=B3" });
});
it("fills along rows when the drag goes sideways", async () => {
  seed({ A5: "10", B5: "20" });
  await mount();
  await down("A5"); await over("B5");
  await dragHandle("C5", "D5");
  expect(dump()).toMatchObject({ C5: "30", D5: "40" });
});
it("steps a single Q1", async () => {
  seed({ A1: "Q1" });
  await mount();
  await down("A1");
  await dragHandle("A3");
  expect(dump()).toMatchObject({ A2: "Q2", A3: "Q3" });
});
it("a drag that stays inside the selection writes nothing, and one that comes back inside cancels", async () => {
  seed({ A1: "1", A2: "2" });
  await mount();
  await down("A1"); await over("A3");
  await dragHandle("A2");
  expect(dump()).toEqual({ A1: "1", A2: "2" });
  await down("A1"); await over("A2");
  await dragHandle("A4", "A2");
  expect(dump()).toEqual({ A1: "1", A2: "2" });
});
it("fills to the last row and no further", async () => {
  seed({ A198: "1", A199: "2" });
  await mount();
  await down("A198"); await over("A199");
  await dragHandle("A200");
  expect(dump()).toMatchObject({ A200: "3" });
  expect(Object.keys(dump()).length).toBe(3);
});
it("shows no fill handle to a viewer", async () => {
  box.readOnly = true;
  await mount();
  await down("A1");
  expect(handle()).toBeNull();
});
it("counts references a fill pushes off the grid", async () => {
  seed({ B3: "=B1" });
  await mount();
  await down("B3");
  await dragHandle("B2");
  expect(dump().B2).toBe("=#REF!");
  expect(toastText()).toMatch(/#REF!/);
});
it("keeps the Charts panel working after a fill", async () => {
  seed({ A1: "1", B1: "2", A2: "3", B2: "4", A5: "1", A6: "2" });
  addSheetChart(box.doc, { kind: "bar", stacked: false, title: "", legend: true, range: "A1:B2", header: true, seriesIn: "cols" });
  await mount();
  await down("A5"); await over("A6");
  await dragHandle("A8");
  expect(document.querySelector('section[aria-label="Charts"] svg')).not.toBeNull();
});

it("shows 200 rows", async () => {
  await mount();
  expect(document.querySelectorAll("tbody tr")).toHaveLength(200);
});

// ---- sizes ----
const table = () => document.querySelector("table") as HTMLTableElement;
const sep = (id: string) => document.querySelector(`[role="separator"][data-resize="${id}"]`) as HTMLElement;
const widths = () => box.doc.getMap<number>("colWidths");
const heights = () => box.doc.getMap<number>("rowHeights");
const mouseAt = (el: Element | Window, type: string, clientX: number, clientY = 0) => act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX, clientY, button: 0 })); });

it("lays the table out with a column per letter and takes stored widths and heights", async () => {
  widths().set("B", 200); heights().set("3", 60);
  await mount();
  expect(table().className).toMatch(/table-fixed/);
  expect(table().querySelectorAll("colgroup col")).toHaveLength(27);
  expect(table().style.getPropertyValue("--col-B")).toBe("200px");
  expect(table().style.getPropertyValue("--col-A")).toBe("");
  const rowEl = (i: number) => document.querySelectorAll("tbody tr")[i] as HTMLElement;
  expect(rowEl(2).style.height).toBe("60px");
  expect(rowEl(0).style.height).toBe("32px");
});
it("re-renders when a peer changes a width", async () => {
  await mount();
  await act(async () => { widths().set("C", 333); });
  expect(table().style.getPropertyValue("--col-C")).toBe("333px");
  await act(async () => { widths().delete("C"); });
  expect(table().style.getPropertyValue("--col-C")).toBe("");
});
it("ignores widths and heights in the shared maps that are not sane numbers", async () => {
  const w = widths(); w.set("A", NaN); w.set("B", -5); w.set("C", 1e9); w.set("D", "wide" as unknown as number); w.set("E", Infinity);
  heights().set("1", 0); heights().set("2", "tall" as unknown as number); heights().set("3", 99999);
  await mount();
  for (const k of ["--col-A", "--col-B", "--col-C", "--col-D", "--col-E"]) expect(["", "120px"]).toContain(table().style.getPropertyValue(k));
  for (let i = 0; i < 3; i++) expect((document.querySelectorAll("tbody tr")[i] as HTMLElement).style.height).toBe("32px");
});
it("drags a column's width without re-rendering the cells, and writes once on release", async () => {
  await mount();
  const h = sep("col-B");
  const before = fmt.calls;
  await mouseAt(h, "mousedown", 100);
  await mouseAt(window, "mousemove", 130);
  await mouseAt(window, "mousemove", 160);
  expect(table().style.getPropertyValue("--col-B")).toBe("180px");
  expect(fmt.calls).toBe(before);
  expect(widths().has("B")).toBe(false);
  await mouseAt(window, "mouseup", 160);
  expect(widths().get("B")).toBe(180);
  await press("z", { ctrlKey: true });
  expect(widths().has("B")).toBe(false);
});
it("clamps a dragged size, and drags a row's height too", async () => {
  await mount();
  await mouseAt(sep("col-A"), "mousedown", 500); await mouseAt(window, "mousemove", 0); await mouseAt(window, "mouseup", 0);
  expect(widths().get("A")).toBe(40);
  await mouseAt(sep("row-2"), "mousedown", 0, 100); await mouseAt(window, "mousemove", 0, 150); await mouseAt(window, "mouseup", 0, 150);
  expect(heights().get("2")).toBe(82);
  await mouseAt(sep("row-4"), "mousedown", 0, 0); await mouseAt(window, "mousemove", 0, 5000); await mouseAt(window, "mouseup", 0, 5000);
  expect(heights().get("4")).toBe(400);
});
it("double-click puts a size back to the default", async () => {
  widths().set("B", 300); heights().set("2", 90);
  await mount();
  await act(async () => { sep("col-B").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
  await act(async () => { sep("row-2").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
  expect(widths().has("B")).toBe(false);
  expect(heights().has("2")).toBe(false);
});
it("arrow keys on a focused handle resize by 10, clamp, and do not move the selection", async () => {
  widths().set("B", 595);
  await mount();
  const key = (el: Element, k: string) => act(async () => { el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })); });
  await key(sep("col-A"), "ArrowRight");
  expect(widths().get("A")).toBe(130);
  await key(sep("col-A"), "ArrowLeft"); await key(sep("col-A"), "ArrowLeft");
  expect(widths().get("A")).toBe(110);
  await key(sep("col-B"), "ArrowRight");
  expect(widths().get("B")).toBe(600);
  await key(sep("row-1"), "ArrowDown");
  expect(heights().get("1")).toBe(42);
  expect(label()).toBe("A1");
  expect(sep("col-A").getAttribute("aria-valuenow")).toBe("110");
  expect(sep("col-A").getAttribute("aria-orientation")).toBe("vertical");
  expect(sep("row-1").getAttribute("aria-orientation")).toBe("horizontal");
});
it("a viewer sees sizes but has no handles", async () => {
  widths().set("B", 200);
  box.readOnly = true;
  await mount();
  expect(document.querySelectorAll('[role="separator"]')).toHaveLength(0);
  expect(table().style.getPropertyValue("--col-B")).toBe("200px");
});
it("the handle sits beside the column's type button, not inside it", async () => {
  await mount();
  const btn = document.querySelector('button[aria-label^="Column B"]')!;
  expect(btn.contains(sep("col-B"))).toBe(false);
  expect(btn.closest("th")!.contains(sep("col-B"))).toBe(true);
});

// ---- insert and delete ----
const ctx = (el: Element) => act(async () => { el.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, button: 2, clientX: 20, clientY: 20 })); });
const menuItems = () => [...document.querySelectorAll('[role="menuitem"]')] as HTMLElement[];
const item = (text: RegExp) => menuItems().find((i) => text.test(i.textContent ?? ""))!;
const choose = (text: RegExp) => act(async () => { item(text).dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })); });
const cellsNow = () => Object.fromEntries([...box.doc.getMap<string>("cells")].sort());
const rowHeader = (n: number) => document.querySelectorAll("tbody tr")[n - 1].querySelector("th") as HTMLElement;

it("a right-click does not start a drag or collapse a block, and opens the menu on the block", async () => {
  await mount();
  await down("B2"); await over("C3"); await mouse(window, "mouseup");
  expect(label()).toBe("B2:C3");
  await mouse(tdAt("B3"), "mousedown", { button: 2 });
  await ctx(tdAt("B3"));
  expect(label()).toBe("B2:C3");
  expect(menuItems().map((i) => i.textContent)).toEqual(expect.arrayContaining([expect.stringMatching(/Insert 2 rows above/), expect.stringMatching(/Delete 2 columns/)]));
});
it("a right-click outside the block moves the selection there first", async () => {
  await mount();
  await down("B2"); await over("C3"); await mouse(window, "mouseup");
  await ctx(tdAt("E5"));
  expect(label()).toBe("E5");
  expect(menuItems().map((i) => i.textContent)).toEqual(expect.arrayContaining([expect.stringMatching(/Insert row above/), expect.stringMatching(/Delete column$/)]));
});
it("Insert rows above shifts cells and formulas by the selection's height, selects the new band, and one undo restores", async () => {
  seed({ A1: "1", A2: "2", A3: "=A1+A2", B3: "=SUM(A1:A2)" });
  await mount();
  await down("A2"); await over("A3"); await mouse(window, "mouseup");
  await ctx(tdAt("A2"));
  await choose(/Insert 2 rows above/);
  expect(cellsNow()).toEqual({ A1: "1", A4: "2", A5: "=A1+A4", B5: "=SUM(A1:A4)" });
  expect(label()).toBe("A2:Z3");
  await press("z", { ctrlKey: true });
  expect(cellsNow()).toEqual({ A1: "1", A2: "2", A3: "=A1+A2", B3: "=SUM(A1:A2)" });
});
it("Insert row below puts the new row after the last selected one", async () => {
  seed({ A1: "x", A2: "y", A3: "z" });
  await mount();
  await down("A2"); await over("A2"); await mouse(window, "mouseup");
  await ctx(tdAt("A2"));
  await choose(/Insert row below/);
  expect(cellsNow()).toEqual({ A1: "x", A2: "y", A4: "z" });
  expect(label()).toBe("A3:Z3");
});
it("Delete row removes the band, turns references into it into #REF!, and selects where it was", async () => {
  seed({ A1: "1", A2: "2", A3: "3", B1: "=A2", B2: "=A3" });
  await mount();
  await down("A2"); await mouse(window, "mouseup");
  await ctx(tdAt("A2"));
  await choose(/Delete row/);
  expect(cellsNow()).toEqual({ A1: "1", A2: "3", B1: "=#REF!" });
  expect(label()).toBe("A2");
  expect(toasts.warning).toHaveBeenCalledWith(expect.stringMatching(/1 reference became #REF!/));
});
it("columns: insert left and delete move cells, column types and widths", async () => {
  seed({ A1: "a", B1: "b", C1: "=B1" });
  box.doc.getMap<string>("columnTypes").set("B", "number");
  box.doc.getMap<number>("colWidths").set("B", 200);
  await mount();
  await down("B1"); await mouse(window, "mouseup");
  await ctx(tdAt("B1"));
  await choose(/Insert column left/);
  expect(cellsNow()).toEqual({ A1: "a", C1: "b", D1: "=C1" });
  expect(box.doc.getMap<string>("columnTypes").get("C")).toBe("number");
  expect(box.doc.getMap<number>("colWidths").get("C")).toBe(200);
  expect(label()).toBe("B1:B200");
  await ctx(tdAt("C1"));
  await choose(/Delete column/);
  expect(cellsNow()).toEqual({ A1: "a", C1: "=#REF!" });
  expect(box.doc.getMap<number>("colWidths").has("C")).toBe(false);
});
it("commits an open cell edit first", async () => {
  seed({ A1: "1" });
  await mount();
  await down("B2"); await act(async () => { tdAt("B2").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
  const input = document.querySelector('input[aria-label="Edit B2"]') as HTMLInputElement;
  await act(async () => { const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!; set.call(input, "typed"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  await act(async () => { input.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); }); // a right-click elsewhere blurs the editor first
  await ctx(rowHeader(5));
  await choose(/Insert row above/);
  expect(cellsNow()).toMatchObject({ B2: "typed" });
});
it("a pending cut is cancelled by an insert elsewhere", async () => {
  seed({ A1: "1", B5: "2" });
  await mount();
  await down("A1"); await mouse(window, "mouseup");
  await fire("cut", clip());
  expect(document.querySelectorAll("td[data-cut]")).toHaveLength(1);
  await ctx(rowHeader(5));
  await choose(/Insert row below/);
  expect(document.querySelectorAll("td[data-cut]")).toHaveLength(0);
});
it("refuses an insert that would push content off the sheet, with a message, and changes nothing", async () => {
  seed({ A200: "last", A1: "x" });
  await mount();
  await down("A1"); await mouse(window, "mouseup");
  await ctx(tdAt("A1"));
  await choose(/Insert row above/);
  expect(cellsNow()).toEqual({ A1: "x", A200: "last" });
  expect(toasts.error).toHaveBeenCalledWith(expect.stringMatching(/1 cell/));
});
it("removes a chart whose data was deleted, says so, and undo brings it back", async () => {
  seed({ A1: "h", A2: "1", A3: "2" });
  addSheetChart(box.doc, { kind: "bar", stacked: false, title: "", legend: true, range: "A2:A3", header: false, seriesIn: "cols" });
  await mount();
  await down("A2"); await over("A3"); await mouse(window, "mouseup");
  await ctx(tdAt("A2"));
  await choose(/Delete 2 rows/);
  expect(box.doc.getArray("charts").length).toBe(0);
  expect(toasts.warning).toHaveBeenCalledWith(expect.stringMatching(/1 chart was removed/));
  await press("z", { ctrlKey: true });
  expect(box.doc.getArray("charts").length).toBe(1);
});
it("publishes a note for the other editors, and shows theirs as a toast once", async () => {
  seed({ A1: "x" });
  await mount();
  await down("A1"); await mouse(window, "mouseup");
  await ctx(tdAt("A1"));
  await choose(/Insert row above/);
  const note = aw.fields.find(([k]) => k === "structure")![1] as { n: number; text: string };
  expect(note.text).toBe("inserted 1 row above row 1"); // the receiver adds the name, from awareness
  expect(aw.fields.find(([k]) => k === "user")![1]).toEqual({ id: "u1", name: "T" });
  aw.states = new Map([[2, { user: { name: "Ana" }, structure: { n: 1, text: "deleted column C" } }]]);
  await act(async () => aw.handlers.forEach((f) => f()));
  aw.states = new Map([[2, { user: { name: "Ana" }, structure: { n: 2, text: "deleted column C" } }]]);
  await act(async () => aw.handlers.forEach((f) => f()));
  await act(async () => aw.handlers.forEach((f) => f()));
  expect(toasts.info).toHaveBeenCalledTimes(1);
  expect(toasts.info).toHaveBeenCalledWith("Ana deleted column C");
});
it("a viewer gets no menu", async () => {
  seed({ A1: "x" });
  box.readOnly = true;
  await mount();
  await ctx(tdAt("A1"));
  expect(menuItems()).toHaveLength(0);
});
it("right-click on a row header offers the row items only", async () => {
  await mount();
  await ctx(rowHeader(4));
  expect(menuItems().map((i) => i.textContent)).toEqual(["Insert row above", "Insert row below", "Delete row"]);
  expect(label()).toBe("A4");
});

// ---- header items, keys ----
const openHeader = (letter: string) => act(async () => { document.querySelector(`button[aria-label^="Column ${letter}"]`)!.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, cancelable: true, button: 0 })); });

it("the column header menu inserts and deletes at that column", async () => {
  seed({ A1: "a", B1: "b", C1: "c" });
  await mount();
  await openHeader("B");
  expect(menuItems().map((i) => i.textContent)).toEqual(expect.arrayContaining(["Insert column left", "Insert column right", "Delete column"]));
  await choose(/Insert column right/);
  expect(cellsNow()).toEqual({ A1: "a", B1: "b", D1: "c" });
  await openHeader("A");
  await choose(/Delete column/);
  expect(cellsNow()).toEqual({ A1: "b", C1: "c" });
});
it("the column header menu acts on the whole selection when the column is in it", async () => {
  seed({ A1: "a", B1: "b", C1: "c", D1: "d" });
  await mount();
  await down("B1"); await over("C1"); await mouse(window, "mouseup");
  await openHeader("C");
  expect(item(/Delete/).textContent).toBe("Delete 2 columns");
  await choose(/Delete 2 columns/);
  expect(cellsNow()).toEqual({ A1: "a", B1: "d" });
});
it("the column header menu acts on its own column when the selection is elsewhere", async () => {
  seed({ A1: "a", B1: "b", C1: "c" });
  await mount();
  await down("A1"); await over("A3"); await mouse(window, "mouseup");
  await openHeader("C");
  expect(item(/Delete/).textContent).toBe("Delete column");
  await choose(/Delete column/);
  expect(cellsNow()).toEqual({ A1: "a", B1: "b" });
});
it("Shift+F10 and the menu key open the cell menu from the keyboard", async () => {
  await mount();
  await down("C3"); await mouse(window, "mouseup");
  await press("F10", { shiftKey: true });
  expect(menuItems().length).toBeGreaterThan(0);
  expect(menuItems().map((i) => i.textContent)).toContain("Insert row above");
});
it("Ctrl+Shift+= inserts a row above, Alt adds columns; Ctrl+- deletes the row, Alt the column", async () => {
  seed({ A1: "a", A2: "b", B2: "c" });
  await mount();
  await down("A2"); await mouse(window, "mouseup");
  await press("+", { ctrlKey: true, shiftKey: true });
  expect(cellsNow()).toEqual({ A1: "a", A3: "b", B3: "c" });
  await press("-", { ctrlKey: true });
  expect(cellsNow()).toEqual({ A1: "a", A2: "b", B2: "c" });
  await down("B2"); await mouse(window, "mouseup");
  await press("=", { ctrlKey: true, shiftKey: true, altKey: true });
  expect(cellsNow()).toEqual({ A1: "a", A2: "b", C2: "c" });
  await press("-", { ctrlKey: true, altKey: true });
  expect(cellsNow()).toEqual({ A1: "a", A2: "b", B2: "c" }); // the blank column that was just inserted is the selection, and it is deleted
});
it("the shortcuts do nothing for a viewer or while typing in a cell", async () => {
  seed({ A1: "a", A2: "b" });
  box.readOnly = true;
  await mount();
  await press("+", { ctrlKey: true, shiftKey: true });
  await press("-", { ctrlKey: true });
  expect(cellsNow()).toEqual({ A1: "a", A2: "b" });
});
it("the shortcuts do nothing while a cell is being edited", async () => {
  seed({ A1: "a", A2: "b" });
  await mount();
  await down("A1"); await act(async () => { tdAt("A1").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
  await act(async () => { (document.querySelector('input[aria-label="Edit A1"]') as HTMLElement).dispatchEvent(new KeyboardEvent("keydown", { key: "-", ctrlKey: true, bubbles: true, cancelable: true })); });
  expect(cellsNow()).toEqual({ A1: "a", A2: "b" });
});

// ---- review findings ----
it("leaves the zoom keys alone with Cmd, and says what a shortcut delete removed", async () => {
  seed({ A1: "a", A2: "b" });
  await mount();
  await down("A2"); await mouse(window, "mouseup");
  await press("-", { metaKey: true });
  await press("=", { metaKey: true, shiftKey: true });
  expect(cellsNow()).toEqual({ A1: "a", A2: "b" });
  await press("-", { ctrlKey: true });
  expect(cellsNow()).toEqual({ A1: "a" });
  expect(toasts.info).toHaveBeenCalledWith("You deleted row 2. Ctrl+Z undoes it.");
});
it("keeps the browser's own right-click menu in the cell editor and for viewers", async () => {
  await mount();
  await act(async () => { tdAt("A1").dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
  const e = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
  await act(async () => { document.querySelector('input[aria-label="Edit A1"]')!.dispatchEvent(e); });
  expect(e.defaultPrevented).toBe(false);
});
it("does not take the browser's menu from a viewer", async () => {
  box.readOnly = true;
  await mount();
  const e = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, button: 2 });
  await act(async () => { tdAt("A1").dispatchEvent(e); });
  expect(e.defaultPrevented).toBe(false);
});
