"use client";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { CHART_LIMITS, type ChartData, type ChartKind, type ChartSource, type ChartSpec } from "@/lib/chart";

export type ChartPatch = Partial<Pick<ChartSpec, "kind" | "stacked" | "title" | "legend">>;

export interface ChartInspectorProps {
  chart: ChartSpec;
  source: ChartSource | null;
  /** The source sheet's name when the viewer can see it in the tree; null otherwise (never stored in the deck). */
  sheetName: string | null;
  canWrite: boolean;
  onPatch: (patch: ChartPatch) => void;
  onData: (data: ChartData) => void;
  /** Refresh the data from the source sheet; omit to hide the button. */
  onUpdate?: () => void;
  updating?: boolean;
}

const KINDS: { value: ChartKind; label: string }[] = [
  { value: "bar", label: "Bar" }, { value: "line", label: "Line" }, { value: "area", label: "Area" }, { value: "pie", label: "Pie" },
];
const field = "w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink disabled:opacity-60";

/** A number cell: keeps what is being typed until it is a number (or empty = no value), and shows the stored value again on blur. */
function ValueCell({ label, value, disabled, onValue }: { label: string; value: number | null; disabled: boolean; onValue: (v: number | null) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <input aria-label={label} inputMode="decimal" disabled={disabled} className={`${field} w-16 min-w-0 px-1`}
      value={draft ?? (value === null ? "" : String(value))}
      onChange={(e) => {
        const t = e.target.value; setDraft(t);
        if (t.trim() === "") { onValue(null); return; }
        const n = Number(t);
        if (Number.isFinite(n) && Math.abs(n) <= CHART_LIMITS.value) onValue(n);
      }}
      onBlur={() => setDraft(null)} />
  );
}

export function ChartInspector({ chart, source, sheetName, canWrite, onPatch, onData, onUpdate, updating }: ChartInspectorProps) {
  const { categories, series } = chart.data;
  const off = !canWrite;
  const stackable = chart.kind === "bar" || chart.kind === "area";
  const setSeries = (j: number, f: (s: ChartData["series"][number]) => ChartData["series"][number]) =>
    onData({ categories, series: series.map((s, k) => (k === j ? f(s) : s)) });
  const when = source?.at ? new Date(source.at).toLocaleString() : "";
  return (
    <div className="space-y-2 text-sm" data-chart-inspector>
      <label className="block">
        <span className="text-xs text-ink-3">Type</span>
        <select aria-label="Chart kind" value={chart.kind} disabled={off} onChange={(e) => onPatch({ kind: e.target.value as ChartKind })} className={`mt-1 ${field}`}>
          {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
        </select>
      </label>
      <label className="block">
        <span className="text-xs text-ink-3">Title</span>
        <input aria-label="Chart title" value={chart.title} maxLength={CHART_LIMITS.title} disabled={off} onChange={(e) => onPatch({ title: e.target.value })} className={`mt-1 ${field}`} />
      </label>
      <div className="flex gap-4">
        <label className="flex items-center gap-1"><input type="checkbox" aria-label="Legend" checked={chart.legend} disabled={off} onChange={(e) => onPatch({ legend: e.target.checked })} />Legend</label>
        <label className="flex items-center gap-1"><input type="checkbox" aria-label="Stacked" checked={chart.stacked} disabled={off || !stackable} onChange={(e) => onPatch({ stacked: e.target.checked })} />Stacked</label>
      </div>

      {source && (
        <div className="rounded border border-border p-2 text-xs text-ink-3">
          <p>{`Data copied from ${sheetName ?? "a sheet"} ${source.range}${when ? ` · ${when}` : ""}`}</p>
          {onUpdate && canWrite && (
            <Button type="button" size="sm" variant="outline" className="mt-1" aria-label="Update from sheet" disabled={updating} onClick={onUpdate}>
              {updating ? "Updating…" : "Update from sheet"}
            </Button>
          )}
        </div>
      )}

      <div className="max-h-72 overflow-auto rounded border border-border">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr>
              <th className="p-1" />
              {series.map((s, j) => (
                <th key={j} className="p-1 align-top">
                  <input aria-label={`Series ${j + 1} name`} value={s.name} maxLength={CHART_LIMITS.name} disabled={off} className={`${field} w-20 min-w-0 px-1`}
                    onChange={(e) => setSeries(j, (x) => ({ ...x, name: e.target.value }))} />
                  <button type="button" aria-label={`Remove series ${j + 1}`} disabled={off || series.length <= 1} className="block text-ink-3 disabled:opacity-40"
                    onClick={() => onData({ categories, series: series.filter((_, k) => k !== j) })}>Remove</button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {categories.map((c, i) => (
              <tr key={i}>
                <td className="p-1">
                  <input aria-label={`Category ${i + 1}`} value={c} maxLength={CHART_LIMITS.name} disabled={off} className={`${field} w-20 min-w-0 px-1`}
                    onChange={(e) => onData({ categories: categories.map((x, k) => (k === i ? e.target.value : x)), series })} />
                  <button type="button" aria-label={`Remove category ${i + 1}`} disabled={off || categories.length <= 1} className="block text-ink-3 disabled:opacity-40"
                    onClick={() => onData({ categories: categories.filter((_, k) => k !== i), series: series.map((s) => ({ ...s, values: s.values.filter((_, k) => k !== i) })) })}>Remove</button>
                </td>
                {series.map((s, j) => (
                  <td key={j} className="p-1">
                    <ValueCell label={`Series ${j + 1}, Category ${i + 1}`} value={s.values[i] ?? null} disabled={off}
                      onValue={(v) => setSeries(j, (x) => ({ ...x, values: categories.map((_, k) => (k === i ? v : x.values[k] ?? null)) }))} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex gap-2">
        <Button type="button" size="sm" variant="outline" aria-label="Add series" disabled={off || series.length >= CHART_LIMITS.series}
          onClick={() => onData({ categories, series: [...series, { name: `Series ${series.length + 1}`, values: categories.map(() => null) }] })}>Add series</Button>
        <Button type="button" size="sm" variant="outline" aria-label="Add category" disabled={off || categories.length >= CHART_LIMITS.categories}
          onClick={() => onData({ categories: [...categories, `Category ${categories.length + 1}`], series: series.map((s) => ({ ...s, values: [...s.values, null] })) })}>Add category</Button>
      </div>
    </div>
  );
}
