// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { addSheetChart } from "@/lib/sheet";
import { SHEET_MIME } from "@/lib/sheet-clipboard";
import SheetEditor from "./sheet-editor";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc, readOnly: false }));
const fmt = vi.hoisted(() => ({ calls: 0 }));
const toasts = vi.hoisted(() => ({ error: vi.fn(), warning: vi.fn(), success: vi.fn(), info: vi.fn() }));
vi.mock("sonner", () => ({ toast: toasts }));
vi.mock("./format", async (importOriginal) => {
  const m = await importOriginal<typeof import("./format")>();
  return { ...m, formatCell: (...a: Parameters<typeof m.formatCell>) => { fmt.calls++; return m.formatCell(...a); } };
});
vi.mock("@/lib/collab/session", () => ({
  useCollab: () => ({ session: { fileId: "f1", doc: box.doc, provider: { awareness: { setLocalStateField: vi.fn() }, setAwarenessField: vi.fn() }, readOnly: box.readOnly }, synced: true, status: "connected", error: null }),
}));
vi.mock("@/lib/collab/awareness", () => ({ usePeers: () => [] }));
vi.mock("@/api/auth", () => ({ useMe: () => ({ data: { id: "u1", display_name: "T" } }) }));
vi.mock("@/hooks/use-page-meta", () => ({ usePageMeta: () => {} }));

let root: Root;
const mount = async () => { const h = document.createElement("div"); document.body.append(h); root = createRoot(h); await act(async () => root.render(createElement(SheetEditor, { file: { id: "f1", name: "S", kind: "sheet" } as never }))); };
beforeEach(() => { box.doc = new Y.Doc(); box.readOnly = false; Object.values(toasts).forEach((f) => f.mockClear()); });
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
