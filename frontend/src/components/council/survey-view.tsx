"use client";

import { AlertTriangle, Download, FlaskConical } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import {
  isActive, useSurvey, useSurveyAction, useSurveyArtifacts, type Run, type SeatRequest, type Survey, type SurveyArtifact, type SurveyGroup, type SurveyTextGroup,
} from "@/api/council";
import { ErrorState, ListSkeleton } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { downloadText } from "@/lib/download";
import { artifactMime, citedFindings, distributionRows, ECHO_LABEL, PAY_LABEL, payRows, percent, phaseText, progressPercent, segmentRows, SURVEY_LABEL, unverifiedText } from "@/lib/survey";
import { cn } from "@/lib/utils";

const card = "rounded-xl border border-border bg-panel p-4";
const words = (key: string) => key.replace(/_/g, " ");

/** The line every results screen carries. */
export function SimulatedLabel() {
  return (
    <p role="note" className="flex items-center gap-2 rounded-lg border border-warning bg-warning/15 px-3 py-2 text-sm font-semibold text-ink">
      <FlaskConical className="size-4 shrink-0 text-warning" aria-hidden />
      {SURVEY_LABEL}
    </p>
  );
}

/** One series (people per rating), so one hue and no legend; every bar has its count beside it. */
function Bars({ title, rows }: { title: string; rows: { label: string; count: number; percent: number }[] }) {
  return (
    <figure className="min-w-0">
      <figcaption className="mb-1.5 text-xs font-medium text-ink-2">{title}</figcaption>
      <ul className="space-y-0.5">
        {rows.map((r) => (
          <li key={r.label} title={`${r.label}: ${r.count} (${r.percent}%)`} className="grid grid-cols-[5.5rem_1fr_4.5rem] items-center gap-2 text-xs hover:bg-raised">
            <span className="truncate text-ink-2">{r.label}</span>
            <span className="h-3 border-l border-border" aria-hidden><span className="block h-full rounded-r-[4px] bg-azure" style={{ width: `${r.percent}%` }} /></span>
            <span className="text-right tabular-nums text-ink-3">{r.count} · {r.percent}%</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

function GroupCharts({ group }: { group: SurveyGroup }) {
  const scores = (key: "problem_severity" | "would_use") => distributionRows(group[key], group.n).map((r) => ({ label: `Rated ${r.score}`, count: r.count, percent: r.percent }));
  const pay = payRows(group.would_pay, group.n);
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Bars title={`Problem severity (mean ${group.problem_severity.mean ?? "-"} of 5)`} rows={scores("problem_severity")} />
      <Bars title={`Would use (mean ${group.would_use.mean ?? "-"} of 5)`} rows={scores("would_use")} />
      <Bars title="Would pay per month" rows={pay} />
    </div>
  );
}

function TextGroups({ title, groups }: { title: string; groups: SurveyTextGroup[] }) {
  return (
    <section aria-label={title} className={card}>
      <h4 className="mb-2 text-sm font-semibold text-ink">{title}</h4>
      <ol className="space-y-2">
        {groups.slice(0, 8).map((g) => (
          <li key={g.label} className="text-sm">
            <p className="flex justify-between gap-2"><span className="text-ink">{g.label}</span><span className="shrink-0 tabular-nums text-ink-3">{g.count} · {Math.round(g.share * 100)}%</span></p>
            <p className="text-xs text-ink-3">{g.examples.map((e) => `“${e}”`).join(", ")}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** How many replies needed the retry, and whether the recovered answers look different. */
function AnswerQuality({ stats }: { stats: NonNullable<Survey["stats"]> }) {
  const r = stats.respondents;
  const rows: [string, SurveyGroup][] = [["Usable first time", stats.by_attempt.first_try], ["Recovered by the retry", stats.by_attempt.recovered]];
  return (
    <section aria-label="Answer quality" className={card}>
      <h4 className="mb-1 text-sm font-semibold text-ink">Answer quality</h4>
      <p className="text-xs text-ink-2">First reply unusable: {r.first_attempt_invalid} ({percent(r.first_attempt_invalid_rate)}). Recovered by the retry: {r.recovered}. Dropped: {r.invalid} ({percent(r.drop_rate)}). Retries with a repetition penalty: {r.loop_retries}.</p>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="text-ink-3"><tr><th className="py-1 pr-3 font-medium">Answers</th><th className="pr-3 font-medium">n</th><th className="pr-3 font-medium">Severity</th><th className="pr-3 font-medium">Would use</th>{payRows({}, 0).map((p) => <th key={p.band} className="pr-3 font-medium">{p.label}</th>)}</tr></thead>
          <tbody>
            {rows.map(([name, g]) => (
              <tr key={name} className="border-t border-border text-ink">
                <td className="py-1 pr-3">{name}</td><td className="pr-3 tabular-nums">{g.n}</td><td className="pr-3 tabular-nums">{g.problem_severity.mean ?? "-"}</td><td className="pr-3 tabular-nums">{g.would_use.mean ?? "-"}</td>
                {payRows(g.would_pay, g.n).map((p) => <td key={p.band} className="pr-3 tabular-nums">{g.n ? `${p.percent}%` : "-"}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-ink-3">A difference between the two rows would mean the retry changes who is counted. Dropped replies cannot be shown: they could not be read.</p>
    </section>
  );
}

const ECHO_TITLES: Record<string, string> = { budget_band: "By the budget each persona was given", pain_severity: "By the pain level each persona was given" };

/** Shares per budget and pain band: attributes the model was told, so it can simply repeat them. */
function EchoTables({ echo }: { echo: NonNullable<Survey["stats"]>["echo"] }) {
  return (
    <section aria-label="Sampler echo check" className={card}>
      <h4 className="mb-2 text-sm font-semibold text-ink">Sampler echo check</h4>
      <p role="note" className="mb-3 rounded-md border border-warning bg-warning/15 px-3 py-2 text-xs font-semibold text-ink">{ECHO_LABEL}</p>
      {Object.entries(ECHO_TITLES).map(([key, title]) => {
        const rows = Object.entries(echo[key] ?? {});
        const deals = Object.keys(rows[0]?.[1].dealbreakers ?? {});
        const cell = "px-2 py-1 text-right tabular-nums";
        return (
          <div key={key} className="mb-3 overflow-x-auto last:mb-0">
            <table className="w-full text-left text-xs">
              <caption className="mb-1 text-left font-medium text-ink-2">{title}</caption>
              <thead className="text-ink-3">
                <tr><th rowSpan={2} className="py-1 pr-2 align-bottom font-medium">Band</th><th rowSpan={2} className="px-2 align-bottom font-medium">n</th><th colSpan={5} className="px-2 text-center font-medium">Would use (1 to 5)</th><th colSpan={5} className="px-2 text-center font-medium">Would pay</th><th colSpan={deals.length} className="px-2 text-center font-medium">Dealbreaker</th></tr>
                <tr>{[1, 2, 3, 4, 5].map((s) => <th key={s} className="px-2 font-medium">{s}</th>)}{payRows({}, 0).map((p) => <th key={p.band} className="px-2 font-medium">{PAY_LABEL[p.band]}</th>)}{deals.map((d) => <th key={d} className="px-2 font-medium">{d}</th>)}</tr>
              </thead>
              <tbody>
                {rows.map(([name, row]) => (
                  <tr key={name} className="border-t border-border text-ink">
                    <th scope="row" className="py-1 pr-2 font-normal">{name}</th><td className={cell}>{row.n}</td>
                    {[1, 2, 3, 4, 5].map((s) => <td key={s} className={cell}>{percent(row.would_use[String(s)])}</td>)}
                    {payRows({}, 0).map((p) => <td key={p.band} className={cell}>{percent(row.would_pay[p.band])}</td>)}
                    {deals.map((d) => <td key={d} className={cell}>{percent(row.dealbreakers[d])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
    </section>
  );
}

function Results({ survey }: { survey: Survey }) {
  const stats = survey.stats;
  const attributes = Object.keys(stats?.segments ?? {});
  const [attribute, setAttribute] = useState("role");
  const [value, setValue] = useState<string | null>(null);
  if (!stats) return <p className="text-sm text-ink-3">Results appear when the survey has finished.</p>;
  const chosen = attributes.includes(attribute) ? attribute : attributes[0];
  const rows = segmentRows(stats.segments, chosen ?? "");
  const shown = rows.find(([v]) => v === value) ?? rows[0];
  const r = stats.respondents;
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-2">{r.valid} valid and {r.invalid} dropped of {r.requested} simulated respondents. {r.distinct_answer_sets} different answer sets among the valid ones.</p>
      {stats.by_attempt && <AnswerQuality stats={stats} />}
      <section aria-label="All respondents" className={card}><h4 className="mb-3 text-sm font-semibold text-ink">All respondents (n={stats.overall.n})</h4><GroupCharts group={stats.overall} /></section>
      {shown && (
        <section aria-label="By segment" className={card}>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h4 className="mr-auto text-sm font-semibold text-ink">By segment</h4>
            <label className="text-xs text-ink-3">Split by{" "}
              <select value={chosen} onChange={(e) => { setAttribute(e.target.value); setValue(null); }} className="h-8 rounded-lg border border-input bg-background px-2 text-sm">
                {attributes.map((a) => <option key={a} value={a}>{words(a)}</option>)}
              </select>
            </label>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-ink-3"><tr><th className="py-1 pr-3 font-medium">{words(chosen ?? "")}</th><th className="pr-3 font-medium">n</th><th className="pr-3 font-medium">Severity (mean)</th><th className="font-medium">Would use (mean)</th></tr></thead>
              <tbody>
                {rows.map(([name, g]) => (
                  <tr key={name} className={cn("border-t border-border", name === shown[0] && "bg-raised")}>
                    <td className="py-1 pr-3"><button type="button" aria-pressed={name === shown[0]} onClick={() => setValue(name)} className="text-left text-ink underline-offset-2 hover:underline">{name}</button></td>
                    <td className="pr-3 tabular-nums">{g.n}</td><td className="pr-3 tabular-nums">{g.problem_severity.mean}</td><td className="tabular-nums">{g.would_use.mean}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mb-2 mt-3 text-xs text-ink-3">Distributions for {words(chosen ?? "")} = {shown[0]} (n={shown[1].n}){shown[1].n < 5 ? ". Very few people: do not read much into this." : ""}</p>
          <GroupCharts group={shown[1]} />
        </section>
      )}
      {stats.echo && <EchoTables echo={stats.echo} />}
      <div className="grid gap-3 xl:grid-cols-3">
        <TextGroups title="Top concerns" groups={stats.concerns} />
        <TextGroups title="Must-haves" groups={stats.must_haves} />
        <TextGroups title="Dealbreakers" groups={stats.dealbreakers} />
      </div>
    </div>
  );
}

function PlanChanges({ survey }: { survey: Survey }) {
  if (!survey.revised_plan) return <p className="text-sm text-ink-3">The revised plan appears after the survey.</p>;
  const findings = survey.findings?.findings ?? [];
  return (
    <div className="space-y-3">
      <section aria-label="Plan before and after" className={card}>
        <h4 className="mb-2 text-sm font-semibold text-ink">Plan: before and after</h4>
        <p className="mb-2 text-xs text-ink-3">Lines marked - are from the original plan, lines marked + from the revised one.</p>
        <div className="max-h-96 overflow-auto rounded-md bg-raised p-2 font-mono text-xs">
          {survey.diff.map((line, i) => (
            <p key={i} className={cn("whitespace-pre-wrap break-words px-1", line.op === "add" && "bg-success/15 text-ink", line.op === "del" && "bg-danger/15 text-ink-2", line.op === "same" && "text-ink-2")}>
              <span aria-hidden>{line.op === "add" ? "+ " : line.op === "del" ? "- " : "  "}</span><span className="sr-only">{line.op === "add" ? "Added: " : line.op === "del" ? "Removed: " : ""}</span>{line.text}
            </p>
          ))}
        </div>
      </section>
      <section aria-label="Changes and their findings" className={card}>
        <h4 className="mb-2 text-sm font-semibold text-ink">Verified changes, with the findings they cite</h4>
        {survey.unverified_changes > 0 && <p role="status" className="mb-3 rounded-md border border-warning bg-warning/15 px-3 py-2 text-sm font-medium text-ink">{unverifiedText(survey.unverified_changes)}</p>}
        {survey.plan_source === "original" && <p className="mb-3 text-sm text-ink-2">No change could be verified, so the contracts and the other files were written from the original plan.</p>}
        <ol className="space-y-3">
          {(survey.changes ?? []).map((c, i) => (
            <li key={i} className="text-sm">
              <p className="text-ink">{c.change}</p>
              {c.why && <p className="text-ink-2">{c.why}</p>}
              <dl className="mt-1 space-y-0.5 rounded-md bg-raised p-2 font-mono text-xs">
                <div><dt className="inline text-ink-3">Before: </dt><dd className="inline break-words text-ink-2">{c.plan_before_quote ?? "(nothing: added)"}</dd></div>
                <div><dt className="inline text-ink-3">After: </dt><dd className="inline break-words text-ink">{c.plan_after_quote}</dd></div>
              </dl>
              <ul className="mt-1 space-y-0.5">{citedFindings(c.finding_ids, findings).map((f) => <li key={f.id} className="text-xs text-ink-3"><span className="mr-1 rounded border border-border px-1 font-mono">{f.id}</span>{f.summary}</li>)}</ul>
              {c.unknown_findings && <p className="mt-1 text-xs text-warning">Also cited ids that are not citable: {c.unknown_findings.join(", ")}</p>}
            </li>
          ))}
        </ol>
        {(survey.changes ?? []).length === 0 && <p className="text-sm text-ink-3">No verified changes.</p>}
        <p className="mt-3 text-xs text-ink-3">Checked by code: both quotes are really in the plans, the new wording is new and the replaced wording is gone. Not checked: that the description matches the quotes, or that the finding supports the change. The comparison above may also show edits no change lists.</p>
      </section>
    </div>
  );
}

function FileBlock({ artifact }: { artifact: SurveyArtifact }) {
  return (
    <section aria-label={artifact.name} className={card}>
      <div className="mb-2 flex items-center gap-2">
        <h4 className="mr-auto font-mono text-sm text-ink">{artifact.name}</h4>
        <Button type="button" size="sm" variant="outline" onClick={() => downloadText(artifact.name.replace(/\//g, "-"), artifact.content, artifactMime(artifact.name))}><Download className="size-3.5" aria-hidden />Download</Button>
      </div>
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-md bg-raised p-2 text-xs text-ink-2">{artifact.content}</pre>
    </section>
  );
}

function Files({ survey, artifacts }: { survey: Survey; artifacts: SurveyArtifact[] }) {
  const contracts = artifacts.filter((a) => a.name === "openapi.yaml" || a.name.startsWith("schemas/"));
  return (
    <div className="space-y-3">
      {survey.contracts_ok === true && <p className="text-sm text-ink-2">The OpenAPI file passed the structural checks (including request bodies and response schemas that point to existing components); the schemas parsed. This does not show that they are correct or complete.</p>}
      {survey.contracts_ok === false && (
        <div role="alert" className="rounded-lg border border-danger p-3 text-sm text-ink">
          <p className="flex items-center gap-2 font-medium"><AlertTriangle className="size-4 text-danger" aria-hidden />Some contracts failed their checks and were not saved.</p>
          <ul className="mt-1 text-xs text-ink-2">{Object.entries(survey.contract_problems ?? {}).map(([name, problems]) => <li key={name}><span className="font-mono">{name}</span>: {problems.join("; ")}</li>)}</ul>
        </div>
      )}
      {contracts.length === 0 && <p className="text-sm text-ink-3">No contract files yet.</p>}
      {contracts.map((a) => <FileBlock key={a.name} artifact={a} />)}
    </div>
  );
}

export function SurveyView({ run, workspaceId, seats, canManage }: { run: Run; workspaceId: string; seats: SeatRequest[]; canManage: boolean }) {
  const survey = useSurvey(workspaceId, run.id, run.status);
  const artifacts = useSurveyArtifacts(workspaceId, run.id, run.status);
  const action = useSurveyAction(workspaceId, run.id);
  if (survey.isPending) return <div className="space-y-3"><SimulatedLabel /><ListSkeleton rows={3} /></div>;
  if (survey.isError) return <ErrorState title="The survey didn't load" error={survey.error} onRetry={() => survey.refetch()} />;
  const data = survey.data;
  const files = artifacts.data?.artifacts ?? [];
  const percent = progressPercent(data.progress);
  const resumable = run.status === "failed" || run.status === "cancelled";
  const go = (a: Parameters<typeof action.mutate>[0]) => action.mutate(a, { onError: (e) => toast.error(e.message) });
  const architecture = files.filter((a) => a.name === "ARCHITECTURE.md");
  return (
    <section aria-label="Founder survey" className="space-y-3">
      <SimulatedLabel />
      <div className={card}>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="mr-auto text-sm font-semibold text-ink">Founder survey: {phaseText(run.status)}</h3>
          {canManage && isActive(run.status) && <Button type="button" size="sm" variant="outline" disabled={action.isPending} onClick={() => go({ kind: "cancel" })}>Cancel run</Button>}
          {canManage && resumable && <Button type="button" size="sm" variant="outline" disabled={action.isPending} onClick={() => go({ kind: "resume", seats })}>Resume run</Button>}
        </div>
        <Progress value={percent} className="mt-3 h-2" aria-label="Survey progress" />
        <p className="mt-1.5 text-xs text-ink-3" aria-live="polite">{data.progress.valid + data.progress.invalid} of {data.progress.total} answered ({percent}%): {data.progress.valid} valid, {data.progress.invalid} dropped. N={data.n}, seed {data.seed}.</p>
        {canManage && resumable && <p className="mt-1 text-xs text-ink-3">Resume keeps the stored answers. If you used your own seats, keep them filled in on the left: their keys are not stored.</p>}
      </div>
      <Tabs defaultValue="results">
        <TabsList>
          <TabsTrigger value="results">Survey results</TabsTrigger>
          <TabsTrigger value="plan">Plan changes</TabsTrigger>
          <TabsTrigger value="contracts">Contracts</TabsTrigger>
          <TabsTrigger value="architecture">Architecture</TabsTrigger>
        </TabsList>
        <TabsContent value="results"><div className="space-y-3"><SimulatedLabel /><Results survey={data} /></div></TabsContent>
        <TabsContent value="plan"><div className="space-y-3"><SimulatedLabel /><PlanChanges survey={data} /></div></TabsContent>
        <TabsContent value="contracts"><div className="space-y-3"><SimulatedLabel /><Files survey={data} artifacts={files} /></div></TabsContent>
        <TabsContent value="architecture"><div className="space-y-3"><SimulatedLabel />
          {data.architecture_ok === false && (
            <div role="alert" className="rounded-lg border border-danger p-3 text-sm text-ink">
              <p className="flex items-center gap-2 font-medium"><AlertTriangle className="size-4 text-danger" aria-hidden />ARCHITECTURE.md was not saved.</p>
              <ul className="mt-1 text-xs text-ink-2">{Object.values(data.architecture_problems ?? {}).flat().map((problem) => <li key={problem}>{problem}</li>)}</ul>
            </div>
          )}
          {data.architecture_ok === true && <p className="text-sm text-ink-2">Checked by code: at least three headings, and every endpoint written with a method is in the contract. Technology choices are not checked: the model was only asked to mark those the plan does not name as Assumption.</p>}
          {architecture.length ? architecture.map((a) => <FileBlock key={a.name} artifact={a} />) : data.architecture_ok === false ? null : <p className="text-sm text-ink-3">ARCHITECTURE.md appears when the council has finished.</p>}
        </div></TabsContent>
      </Tabs>
    </section>
  );
}
