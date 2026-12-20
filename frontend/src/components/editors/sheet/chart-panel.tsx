"use client";
import { useMemo, useState, useSyncExternalStore } from "react";
import { toast } from "sonner";
import { ChartView } from "@/components/chart/chart-view";
import { Button } from "@/components/ui/button";
import { chartFromRange, chartLabel, parseRange, type ChartKind, type ChartSource, type ChartSpec } from "@/lib/chart";
import { cellKey, ROWS, type SheetEngine } from "@/lib/formula";
import { addSheetChart, deleteSheetChart, MAX_SHEET_CHARTS, readCharts, updateSheetChart, type SheetChart } from "@/lib/sheet";
import { chartClipboardPayload, CLIPBOARD_MIME } from "@/lib/slide-clipboard";

type Draft = Omit<SheetChart, "id"> & { id: string | null };
const NEW: Draft = { id: null, kind: "bar", stacked: false, title: "", legend: true, range: "A1:D6", header: true, seriesIn: "cols" };
const COLORS = { text: "currentColor", muted: "currentColor", grid: "rgba(128,128,128,0.35)" };
const field = "w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink disabled:opacity-60";

/** The cells of `range` as computed text, row by row (formulas show their results). */
function cellsOf(engine: SheetEngine, range: string): string[][] {
  const r = parseRange(range); if (!r) return [];
  return Array.from({ length: r.r1 - r.r0 + 1 }, (_, i) => Array.from({ length: r.c1 - r.c0 + 1 }, (_, j) => engine.display(cellKey(r.c0 + j, r.r0 + i))));
}
const specOf = (engine: SheetEngine, c: Omit<SheetChart, "id">): ChartSpec => ({
  kind: c.kind, stacked: c.stacked, title: c.title, legend: c.legend, data: chartFromRange(cellsOf(engine, c.range), { header: c.header, seriesIn: c.seriesIn }),
});

/** Put one chart on the slides clipboard: inside a real copy event, because only there may a custom type be written. */
function copyForSlides(engine: SheetEngine, fileId: string, c: SheetChart) {
  const source: ChartSource = { fileId, range: c.range, header: c.header, seriesIn: c.seriesIn, at: new Date().toISOString() };
  const payload = chartClipboardPayload(specOf(engine, c), source);
  const onCopy = (e: ClipboardEvent) => {
    e.clipboardData?.setData(CLIPBOARD_MIME, payload);
    e.clipboardData?.setData("text/plain", cellsOf(engine, c.range).map((r) => r.join("\t")).join("\n"));
    e.preventDefault();
  };
  document.addEventListener("copy", onCopy, { once: true });
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  document.removeEventListener("copy", onCopy);
  if (!ok) toast.error("Select the chart and press Ctrl+C");
}

export function ChartPanel({ doc, engine, fileId, readOnly }: { doc: import("yjs").Doc; engine: SheetEngine; fileId: string; readOnly: boolean }) {
  const arr = useMemo(() => doc.getArray<unknown>("charts"), [doc]);
  const store = useMemo(() => {
    let v = 0;
    return { subscribe(cb: () => void) { const f = () => { v++; cb(); }; arr.observeDeep(f); return () => arr.unobserveDeep(f); }, get: () => v };
  }, [arr]);
  useSyncExternalStore(store.subscribe, store.get, () => 0);
  const charts = readCharts(doc);
  const [draft, setDraft] = useState<Draft | null>(null);
  const valid = draft ? parseRange(draft.range) !== null : false;
  const set = (p: Partial<Draft>) => setDraft((d) => (d ? { ...d, ...p } : d));
  const save = () => {
    if (!draft || !valid) return;
    const { id, ...rest } = draft;
    if (id) updateSheetChart(doc, id, rest); else addSheetChart(doc, rest);
    setDraft(null);
  };
  return (
    <section aria-label="Charts" className="flex h-full w-80 shrink-0 flex-col gap-3 overflow-auto border-l border-border bg-background p-3 text-ink">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium">Charts</h2>
        {!readOnly && <Button type="button" size="sm" variant="outline" aria-label="Add chart" disabled={charts.length >= MAX_SHEET_CHARTS || draft !== null} onClick={() => setDraft(NEW)}>Add chart</Button>}
      </div>

      {draft && !readOnly && (
        <div className="space-y-2 rounded border border-border p-2">
          <label className="block text-xs text-ink-2">Range
            <input aria-label="Chart range" value={draft.range} maxLength={12} onChange={(e) => set({ range: e.target.value })} className={`mt-1 font-mono ${field}`} aria-invalid={!valid} />
          </label>
          {!valid && <p className="text-xs text-danger" role="alert">Enter a range like A1:D6 (columns A–Z, rows 1–{ROWS})</p>}
          <label className="block text-xs text-ink-2">Type
            <select aria-label="Chart kind" value={draft.kind} onChange={(e) => set({ kind: e.target.value as ChartKind })} className={`mt-1 ${field}`}>
              {(["bar", "line", "area", "pie"] as const).map((k) => <option key={k} value={k}>{k[0].toUpperCase() + k.slice(1)}</option>)}
            </select>
          </label>
          <label className="block text-xs text-ink-2">Title
            <input aria-label="Chart title" value={draft.title} maxLength={100} onChange={(e) => set({ title: e.target.value })} className={`mt-1 ${field}`} />
          </label>
          <label className="block text-xs text-ink-2">Series in
            <select aria-label="Series in" value={draft.seriesIn} onChange={(e) => set({ seriesIn: e.target.value as "cols" | "rows" })} className={`mt-1 ${field}`}>
              <option value="cols">Columns</option><option value="rows">Rows</option>
            </select>
          </label>
          <div className="flex flex-wrap gap-3 text-xs">
            <label className="flex items-center gap-1"><input type="checkbox" aria-label="First row is a header" checked={draft.header} onChange={(e) => set({ header: e.target.checked })} />Header row and column</label>
            <label className="flex items-center gap-1"><input type="checkbox" aria-label="Legend" checked={draft.legend} onChange={(e) => set({ legend: e.target.checked })} />Legend</label>
            <label className="flex items-center gap-1"><input type="checkbox" aria-label="Stacked" checked={draft.stacked} disabled={draft.kind === "line" || draft.kind === "pie"} onChange={(e) => set({ stacked: e.target.checked })} />Stacked</label>
          </div>
          <div data-chart-preview className="overflow-hidden rounded border border-border">
            <ChartView spec={specOf(engine, draft)} width={288} height={180} colors={COLORS} />
          </div>
          <div className="flex gap-2">
            <Button type="button" size="sm" aria-label="Save chart" disabled={!valid} onClick={save}>Save</Button>
            <Button type="button" size="sm" variant="outline" aria-label="Cancel" onClick={() => setDraft(null)}>Cancel</Button>
          </div>
        </div>
      )}

      {charts.length === 0 && !draft && <p className="text-xs text-ink-3">{readOnly ? "No charts in this sheet." : "Add a chart from a block of cells, like A1:D6."}</p>}
      {charts.map((c) => {
        const spec = specOf(engine, c);
        return (
          <div key={c.id} data-chart-card tabIndex={0} role="group" aria-label={chartLabel(spec)}
            onCopy={(e) => {
              const source: ChartSource = { fileId, range: c.range, header: c.header, seriesIn: c.seriesIn, at: new Date().toISOString() };
              e.clipboardData.setData(CLIPBOARD_MIME, chartClipboardPayload(spec, source));
              e.clipboardData.setData("text/plain", cellsOf(engine, c.range).map((r) => r.join("\t")).join("\n"));
              e.preventDefault();
            }}
            className="space-y-1 rounded border border-border p-2 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none">
            <div className="overflow-hidden"><ChartView spec={spec} width={288} height={180} colors={COLORS} /></div>
            <div className="flex flex-wrap items-center gap-1 text-xs">
              <span className="font-mono text-ink-3">{c.range}</span>
              <span className="grow" />
              <Button type="button" size="sm" variant="ghost" aria-label="Copy for slides" onClick={() => copyForSlides(engine, fileId, c)}>Copy for slides</Button>
              {!readOnly && <Button type="button" size="sm" variant="ghost" aria-label="Edit chart" onClick={() => setDraft({ ...c })}>Edit</Button>}
              {!readOnly && <Button type="button" size="sm" variant="ghost" aria-label="Delete chart" onClick={() => deleteSheetChart(doc, c.id)}>Delete</Button>}
            </div>
          </div>
        );
      })}
    </section>
  );
}
