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
import { artifactMime, citedFindings, distributionRows, PAY_LABEL, phaseText, progressPercent, segmentRows, SURVEY_LABEL } from "@/lib/survey";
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
  const pay = Object.entries(group.would_pay).map(([band, count]) => ({ label: PAY_LABEL[band] ?? band, count, percent: group.n ? Math.round((100 * count) / group.n) : 0 }));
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
        <h4 className="mb-2 text-sm font-semibold text-ink">Changes, with the findings they cite</h4>
        <ol className="space-y-3">
          {(survey.changes ?? []).map((c, i) => (
            <li key={i} className="text-sm">
              <p className="text-ink">{c.change}</p>
              {c.why && <p className="text-ink-2">{c.why}</p>}
              <ul className="mt-1 space-y-0.5">{citedFindings(c.findings, findings).map((f) => <li key={f.id} className="text-xs text-ink-3"><span className="mr-1 rounded border border-border px-1 font-mono">{f.id}</span>{f.summary}</li>)}</ul>
              {c.unknown_findings && <p className="mt-1 text-xs text-warning">Also cited ids that do not exist: {c.unknown_findings.join(", ")}</p>}
            </li>
          ))}
        </ol>
        {(survey.rejected_changes?.length ?? 0) > 0 && <p className="mt-3 text-xs text-warning">{survey.rejected_changes?.length} proposed change(s) cited no existing finding and are not listed.</p>}
        <p className="mt-3 text-xs text-ink-3">A citation shows which finding the model named. It does not show that the finding really supports the change: check it.</p>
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
      {survey.contracts_ok === true && <p className="text-sm text-ink-2">The OpenAPI file parsed and passed a basic structural check; the schemas parsed. This does not show that they are correct or complete.</p>}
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
        <TabsContent value="architecture"><div className="space-y-3"><SimulatedLabel />{architecture.length ? architecture.map((a) => <FileBlock key={a.name} artifact={a} />) : <p className="text-sm text-ink-3">ARCHITECTURE.md appears when the council has finished.</p>}</div></TabsContent>
      </Tabs>
    </section>
  );
}
