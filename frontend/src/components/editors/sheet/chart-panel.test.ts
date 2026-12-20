// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { cellKey, SheetEngine } from "@/lib/formula";
import { addSheetChart, readCharts } from "@/lib/sheet";
import { CLIPBOARD_MIME, parseClipboard } from "@/lib/slide-clipboard";
import { ChartPanel } from "./chart-panel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const toasts = vi.hoisted(() => ({ error: vi.fn() }));
vi.mock("sonner", () => ({ toast: toasts }));

let root: Root; let doc: Y.Doc; let engine: SheetEngine;
const base = { kind: "bar" as const, stacked: false, title: "Sales", legend: true, range: "A1:B3", header: true, seriesIn: "cols" as const };
const load = (rows: string[][]) => engine.load(rows.flatMap((r, ri) => r.map((v, ci) => [cellKey(ci, ri), v] as const)));
const mount = async (over: Record<string, unknown> = {}) => act(async () => root.render(createElement(ChartPanel, { doc, engine, fileId: "sheet1", readOnly: false, ...over } as never)));
const q = <T extends Element>(sel: string) => document.querySelector<T>(sel);
const label = (l: string) => q<HTMLElement>(`[aria-label="${l}"]`) as HTMLInputElement & HTMLSelectElement;
const click = (el: Element) => act(async () => (el as HTMLElement).click());
const setValue = (el: HTMLInputElement | HTMLSelectElement, v: string) => act(async () => {
  Object.getOwnPropertyDescriptor(el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype, "value")!.set!.call(el, v);
  el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
});
/** A copy event on `el` with a recording clipboard; returns what was set on it and whether the default was prevented. */
const copyOn = (el: Element) => {
  const data = new Map<string, string>();
  const ev = new Event("copy", { bubbles: true, cancelable: true }) as Event & { clipboardData: unknown };
  ev.clipboardData = { setData: (t: string, v: string) => data.set(t, v), getData: (t: string) => data.get(t) ?? "" };
  act(() => { el.dispatchEvent(ev); });
  return { data, prevented: ev.defaultPrevented };
};

beforeEach(() => {
  doc = new Y.Doc(); engine = new SheetEngine();
  load([["Region", "Sales"], ["North", "10"], ["South", "=5+7"]]);
  const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  document.execCommand = vi.fn(() => true);
  toasts.error.mockClear();
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

describe("ChartPanel", () => {
  it("adds a chart from typed range text with a live preview, refusing an invalid range", async () => {
    await mount();
    await click(label("Add chart")!);
    expect(q('[data-chart-preview] svg[role="img"]')).not.toBeNull();
    await setValue(label("Chart range")!, "nonsense");
    expect(document.body.textContent).toContain("Enter a range like A1:D6"); expect((label("Save chart") as unknown as HTMLButtonElement).disabled).toBe(true);
    await setValue(label("Chart range")!, "a1:b3"); await setValue(label("Chart title")!, "Sales"); await click(label("Save chart")!);
    expect(readCharts(doc)).toMatchObject([{ range: "A1:B3", title: "Sales", kind: "bar", header: true, seriesIn: "cols" }]);
    expect(q('[aria-label="Charts"] [data-chart-card]')).not.toBeNull();
  });
  it("edits a chart's kind, stacking, header and orientation, and deletes it", async () => {
    const id = addSheetChart(doc, base)!;
    await mount();
    await click(label("Edit chart")!);
    await setValue(label("Chart kind")!, "area"); await click(label("Stacked")!); await click(label("First row is a header")!); await setValue(label("Series in")!, "rows");
    await click(label("Save chart")!);
    expect(readCharts(doc)[0]).toMatchObject({ id, kind: "area", stacked: true, header: false, seriesIn: "rows" });
    await click(label("Delete chart")!); expect(readCharts(doc)).toEqual([]);
  });
  it("shows a viewer the charts and no Add, Edit or Delete", async () => {
    addSheetChart(doc, base);
    await mount({ readOnly: true });
    expect(q("[data-chart-card]")).not.toBeNull();
    for (const l of ["Add chart", "Edit chart", "Delete chart"]) expect(label(l)).toBeNull();
    expect(label("Copy for slides")).not.toBeNull();
  });
  it("Copy for slides puts the chart, with computed formula values and its source, on the slides clipboard", async () => {
    addSheetChart(doc, base);
    await mount();
    let got: ReturnType<typeof copyOn> | null = null;
    (document.execCommand as ReturnType<typeof vi.fn>).mockImplementation(() => { got = copyOn(document.body); return true; });
    await click(label("Copy for slides")!);
    expect(got!.prevented).toBe(true);
    const p = parseClipboard(got!.data.get(CLIPBOARD_MIME)!)!;
    expect(p.elements[0]).toMatchObject({ type: "chart", chart: { kind: "bar", title: "Sales", data: { categories: ["North", "South"], series: [{ name: "Sales", values: [10, 12] }] } }, source: { fileId: "sheet1", range: "A1:B3", header: true, seriesIn: "cols" } });
    expect(Number.isNaN(Date.parse(p.elements[0].source!.at))).toBe(false);
    expect(toasts.error).not.toHaveBeenCalled();
  });
  it("says what to do when the browser refuses the copy", async () => {
    addSheetChart(doc, base); await mount();
    (document.execCommand as ReturnType<typeof vi.fn>).mockReturnValue(false);
    await click(label("Copy for slides")!);
    expect(toasts.error).toHaveBeenCalledWith("Select the chart and press Ctrl+C");
  });
  it("Ctrl+C on a focused chart card sets the payload; a copy inside the range input is left alone", async () => {
    addSheetChart(doc, base); await mount();
    const card = q("[data-chart-card]")!;
    const r = copyOn(card); expect(r.prevented).toBe(true); expect(parseClipboard(r.data.get(CLIPBOARD_MIME)!)!.elements[0].type).toBe("chart");
    await click(label("Add chart")!);
    const inRange = copyOn(label("Chart range")!); expect(inRange.prevented).toBe(false); expect(inRange.data.size).toBe(0);
  });
  it("draws a chart over an empty range as 'No data' without breaking", async () => {
    addSheetChart(doc, { ...base, range: "D10:E12" }); await mount();
    expect(q("[data-chart-card]")!.textContent).toContain("No data");
  });
});
