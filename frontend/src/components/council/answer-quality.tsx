/** How many replies needed the retry, and whether the recovered answers look different. The
 *  two kinds of answer are columns, so the table fits a phone. */
import type { SurveyGroup, SurveyStats } from "@/api/council";
import { payRows, percent } from "@/lib/survey";

export function AnswerQuality({ stats }: { stats: SurveyStats }) {
  const r = stats.respondents;
  const groups: SurveyGroup[] = [stats.by_attempt.first_try, stats.by_attempt.recovered];
  const rows: [string, (g: SurveyGroup) => string][] = [
    ["Answers", (g) => String(g.n)],
    ["Severity (mean)", (g) => String(g.problem_severity.mean ?? "-")],
    ["Would use (mean)", (g) => String(g.would_use.mean ?? "-")],
    ...payRows({}, 0).map((band, i): [string, (g: SurveyGroup) => string] => [`Pay: ${band.label}`, (g) => (g.n ? `${payRows(g.would_pay, g.n)[i].percent}%` : "-")]),
  ];
  return (
    <section aria-label="Answer quality" className="min-w-0 rounded-xl border border-border bg-panel p-3 sm:p-4">
      <h4 className="mb-1 text-sm font-semibold text-ink">Answer quality</h4>
      <p className="text-xs text-ink-2">First reply unusable: {r.first_attempt_invalid} ({percent(r.first_attempt_invalid_rate)}). Recovered by the retry: {r.recovered}. Dropped: {r.invalid} ({percent(r.drop_rate)}). Retries with a repetition penalty: {r.loop_retries}.</p>
      <table className="mt-2 w-full table-fixed text-xs">
        <thead className="text-ink-3">
          <tr>
            <th scope="col" className="w-[40%] py-1 text-left font-medium">Measure</th>
            <th scope="col" className="break-words text-right font-medium">Usable first time</th>
            <th scope="col" className="break-words text-right font-medium">Recovered by the retry</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, value]) => (
            <tr key={name} className="border-t border-border text-ink">
              <th scope="row" className="break-words py-1 text-left font-normal">{name}</th>
              {groups.map((g, i) => <td key={i} className="text-right tabular-nums">{value(g)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-xs text-ink-3">A difference between the columns would mean the retry changes who is counted. Dropped replies cannot be shown: they could not be read.</p>
    </section>
  );
}
