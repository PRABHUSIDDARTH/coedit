// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { addSheetChart } from "@/lib/sheet";
import SheetEditor from "./sheet-editor";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc, readOnly: false }));
const fmt = vi.hoisted(() => ({ calls: 0 }));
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
beforeEach(() => { box.doc = new Y.Doc(); box.readOnly = false; });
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
