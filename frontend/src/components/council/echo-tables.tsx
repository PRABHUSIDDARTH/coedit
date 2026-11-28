/** The sampler-echo tables: shares per budget and pain band. Narrow on purpose: three small
 *  fixed-width tables per attribute, so they fit a card on a phone without scrolling. */
import type { SurveyEchoRow } from "@/api/council";
import { ASSIGNED_NOTE, bandRows, dealColumns, ECHO_LABEL, PAY_BANDS, percent } from "@/lib/survey";

const TITLES: [string, string][] = [["budget_band", "By the budget each persona was given"], ["pain_severity", "By the pain level each persona was given"]];
const PAY_SHORT = ["$0", "<$10", "$10-29", "$30-99", "$100+"];
const LETTERS = "ABCDEF";

type Column = { key: string; head: string; title?: string; share: (row: SurveyEchoRow) => number | undefined };

function BandTable({ caption, rows, columns }: { caption: string; rows: [string, SurveyEchoRow][]; columns: Column[] }) {
  return (
    <table className="w-full table-fixed text-[11px] leading-tight">
      <caption className="mb-1 text-left text-ink-3">{caption}</caption>
      <thead className="text-ink-3">
        <tr>
          <th scope="col" className="w-[22%] py-1 text-left font-medium">Band</th>
          <th scope="col" className="w-[9%] text-right font-medium">n</th>
          {columns.map((c) => <th key={c.key} scope="col" className="break-words text-right font-medium">{c.title ? <abbr title={c.title} className="no-underline">{c.head}</abbr> : c.head}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, row]) => (
          <tr key={name} className="border-t border-border text-ink">
            <th scope="row" className="break-words py-1 text-left font-normal">{name}</th>
            <td className="text-right tabular-nums">{row.n}</td>
            {columns.map((c) => <td key={c.key} className="text-right tabular-nums">{percent(c.share(row))}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function EchoTables({ echo }: { echo: Record<string, Record<string, SurveyEchoRow>> }) {
  return (
    <section aria-label="Sampler echo check" className="min-w-0 rounded-xl border border-border bg-panel p-3 sm:p-4">
      <h4 className="mb-2 text-sm font-semibold text-ink">Sampler echo check</h4>
      <p role="note" className="mb-2 rounded-md border border-warning bg-warning/15 px-3 py-2 text-xs font-semibold text-ink">{ECHO_LABEL}</p>
      <p className="mb-3 text-xs text-ink-2">{ASSIGNED_NOTE}</p>
      {TITLES.map(([attribute, title]) => {
        const rows = bandRows(echo[attribute] ?? {}, attribute);
        if (rows.length === 0) return null;
        const deals = dealColumns(rows.map(([, row]) => row));
        return (
          <div key={attribute} className="mb-4 space-y-3 last:mb-0">
            <h5 className="text-xs font-medium text-ink-2">{title}</h5>
            <BandTable caption="Would use, rated 1 to 5" rows={rows} columns={[1, 2, 3, 4, 5].map((s) => ({ key: String(s), head: String(s), share: (r) => r.would_use[String(s)] }))} />
            <BandTable caption="Would pay per month" rows={rows} columns={PAY_BANDS.map((band, i) => ({ key: band, head: PAY_SHORT[i], share: (r) => r.would_pay[band] }))} />
            <BandTable caption="Dealbreaker (letters below)" rows={rows} columns={deals.map((label, i) => ({ key: label, head: LETTERS[i] ?? "?", title: label, share: (r) => r.dealbreakers[label] }))} />
            <ul className="space-y-0.5 text-[11px] text-ink-3">{deals.map((label, i) => <li key={label} className="break-words"><span className="font-mono">{LETTERS[i] ?? "?"}</span> {label}</li>)}</ul>
          </div>
        );
      })}
    </section>
  );
}
