// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { addSheetChart } from "@/lib/sheet";
import SheetEditor from "./sheet-editor";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc }));
vi.mock("@/lib/collab/session", () => ({
  useCollab: () => ({ session: { fileId: "f1", doc: box.doc, provider: { awareness: { setLocalStateField: vi.fn() }, setAwarenessField: vi.fn() }, readOnly: false }, synced: true, status: "connected", error: null }),
}));
vi.mock("@/lib/collab/awareness", () => ({ usePeers: () => [] }));
vi.mock("@/api/auth", () => ({ useMe: () => ({ data: { id: "u1", display_name: "T" } }) }));
vi.mock("@/hooks/use-page-meta", () => ({ usePageMeta: () => {} }));

let root: Root;
const mount = async () => { const h = document.createElement("div"); document.body.append(h); root = createRoot(h); await act(async () => root.render(createElement(SheetEditor, { file: { id: "f1", name: "S", kind: "sheet" } as never }))); };
beforeEach(() => { box.doc = new Y.Doc(); });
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
