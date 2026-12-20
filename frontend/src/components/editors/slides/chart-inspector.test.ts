// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHART_LIMITS, DEFAULT_CHART, type ChartSpec } from "@/lib/chart";
import { ChartInspector } from "./chart-inspector";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
const src = { fileId: "f1", range: "A1:C4", header: true, seriesIn: "cols" as const, at: "2026-12-20T10:00:00.000Z" };
const mount = async (over: Record<string, unknown> = {}) => {
  const h = { onPatch: vi.fn(), onData: vi.fn(), onUpdate: vi.fn() };
  const props = { chart: DEFAULT_CHART, source: null, sheetName: null, canWrite: true, ...h, ...over };
  await act(async () => root.render(createElement(ChartInspector, props as never)));
  return h;
};
const q = <T extends HTMLElement>(sel: string) => document.querySelector<T>(sel)!;
const label = (l: string) => q<HTMLInputElement>(`[aria-label="${l}"]`);
const setValue = (el: HTMLInputElement | HTMLSelectElement, v: string) => act(async () => {
  const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, v);
  el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
});
const click = (el: Element) => act(async () => (el as HTMLElement).click());
beforeEach(() => { const host = document.createElement("div"); document.body.append(host); root = createRoot(host); });
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

describe("ChartInspector", () => {
  it("patches kind, title, legend and stacked; stacked only applies to bar and area", async () => {
    const h = await mount();
    await setValue(label("Chart kind") as unknown as HTMLSelectElement, "line"); expect(h.onPatch).toHaveBeenLastCalledWith({ kind: "line" });
    await setValue(label("Chart title"), "Sales"); expect(h.onPatch).toHaveBeenLastCalledWith({ title: "Sales" });
    expect(label("Chart title").maxLength).toBe(CHART_LIMITS.title);
    await click(label("Legend")); expect(h.onPatch).toHaveBeenLastCalledWith({ legend: false });
    await click(label("Stacked")); expect(h.onPatch).toHaveBeenLastCalledWith({ stacked: true });
    for (const kind of ["line", "pie"] as const) { await mount({ chart: { ...DEFAULT_CHART, kind } as ChartSpec }); expect(label("Stacked").disabled).toBe(true); }
  });
  it("edits names and values; empty means null and text is refused", async () => {
    const h = await mount();
    await setValue(label("Series 1 name"), "Revenue");
    expect(h.onData).toHaveBeenLastCalledWith({ ...DEFAULT_CHART.data, series: [{ name: "Revenue", values: [4, 6, 5] }, DEFAULT_CHART.data.series[1]] });
    await setValue(label("Category 2"), "Feb");
    expect(h.onData.mock.lastCall![0].categories).toEqual(["Q1", "Feb", "Q3"]);
    await setValue(label("Series 1, Category 3"), "12.5"); expect(h.onData.mock.lastCall![0].series[0].values).toEqual([4, 6, 12.5]);
    await setValue(label("Series 1, Category 1"), ""); expect(h.onData.mock.lastCall![0].series[0].values).toEqual([null, 6, 5]);
    h.onData.mockClear(); await setValue(label("Series 1, Category 2"), "abc"); expect(h.onData).not.toHaveBeenCalled();
  });
  it("adds and removes series and categories within the caps, keeping at least one of each", async () => {
    const h = await mount();
    await click(q('[aria-label="Add series"]'));
    expect(h.onData.mock.lastCall![0].series.at(-1)).toEqual({ name: "Series 3", values: [null, null, null] });
    await click(q('[aria-label="Add category"]'));
    expect(h.onData.mock.lastCall![0].categories.at(-1)).toBe("Category 4");
    expect(h.onData.mock.lastCall![0].series.every((s: { values: unknown[] }) => s.values.length === 4)).toBe(true);
    await click(q('[aria-label="Remove series 1"]')); expect(h.onData.mock.lastCall![0].series.map((s: { name: string }) => s.name)).toEqual(["Series 2"]);
    await click(q('[aria-label="Remove category 1"]')); expect(h.onData.mock.lastCall![0].categories).toEqual(["Q2", "Q3"]);
    const one = { categories: ["a"], series: [{ name: "s", values: [1] }] };
    await mount({ chart: { ...DEFAULT_CHART, data: one } });
    expect(q<HTMLButtonElement>('[aria-label="Remove series 1"]').disabled).toBe(true);
    expect(q<HTMLButtonElement>('[aria-label="Remove category 1"]').disabled).toBe(true);
    const full = { categories: Array.from({ length: 50 }, (_, i) => `c${i}`), series: Array.from({ length: 10 }, (_, i) => ({ name: `s${i}`, values: Array(50).fill(1) })) };
    await mount({ chart: { ...DEFAULT_CHART, data: full } });
    expect(q<HTMLButtonElement>('[aria-label="Add series"]').disabled).toBe(true);
    expect(q<HTMLButtonElement>('[aria-label="Add category"]').disabled).toBe(true);
  });
  it("says the data is a copy, naming the sheet when it is known", async () => {
    await mount({ source: src, sheetName: "Budget" });
    expect(document.body.textContent).toMatch(/Data copied from Budget A1:C4/);
    await mount({ source: src, sheetName: null });
    expect(document.body.textContent).toMatch(/Data copied from a sheet A1:C4/);
    await mount(); expect(document.body.textContent).not.toContain("Data copied");
  });
  it("shows Update only to writers when an updater is given, and disables it while updating", async () => {
    const h = await mount({ source: src });
    await click(q('[aria-label="Update from sheet"]')); expect(h.onUpdate).toHaveBeenCalledTimes(1);
    await mount({ source: src, updating: true }); expect(q<HTMLButtonElement>('[aria-label="Update from sheet"]').disabled).toBe(true);
    await mount({ source: src, onUpdate: undefined }); expect(document.querySelector('[aria-label="Update from sheet"]')).toBeNull();
    await mount({ source: src, canWrite: false }); expect(document.querySelector('[aria-label="Update from sheet"]')).toBeNull();
  });
  it("gives a viewer a read-only view", async () => {
    await mount({ canWrite: false });
    for (const e of document.querySelectorAll("input, select, button")) expect((e as HTMLInputElement).disabled || (e as HTMLInputElement).readOnly).toBe(true);
  });
});
