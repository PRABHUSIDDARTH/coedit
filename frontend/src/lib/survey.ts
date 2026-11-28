/** Founder-survey logic the screens share. No React here, so it can be tested directly. */

import type { RunStatus, SurveyDistribution, SurveyFinding, SurveyGroup, SurveyProgress } from "@/api/council";

/** Must be visible on every results screen; the API puts the same line in every export. */
export const SURVEY_LABEL = "Simulated respondents - hypotheses to test, not market evidence";

export const SURVEY_N_CHOICES = [50, 200, 500, 1000];

export const PAY_LABEL: Record<string, string> = {
  nothing: "Nothing",
  under_10: "Under $10",
  "10_to_29": "$10 to $29",
  "30_to_99": "$30 to $99",
  "100_or_more": "$100 or more",
};

export const clampN = (n: number, max: number): number => (Number.isFinite(n) ? Math.min(max, Math.max(1, Math.round(n))) : 1);

/** The `survey` object of a start request. An empty or unusable seed lets the server pick one. */
export function surveyRequest(n: number, seed: string): { n: number; seed?: number } {
  const text = seed.trim();
  return /^\d{1,9}$/.test(text) ? { n, seed: Number(text) } : { n };
}

export const progressPercent = (p: SurveyProgress): number => (p.total ? Math.round((100 * (p.valid + p.invalid)) / p.total) : 0);

const PHASES: Partial<Record<RunStatus, string>> = {
  queued: "Starting",
  surveying: "Asking the simulated respondents",
  revising: "Revising the plan from the findings",
  contracting: "Writing the contracts",
  drafting: "Council drafts of the revised plan",
  critiquing: "Council critiques",
  synthesizing: "Writing the architecture and other files",
  done: "Finished",
  failed: "Failed",
  capped: "Stopped at the cap",
  cancelled: "Cancelled",
};
export const phaseText = (status: RunStatus): string => PHASES[status] ?? "";

export function distributionRows(d: SurveyDistribution, n: number): { score: number; count: number; percent: number }[] {
  return [1, 2, 3, 4, 5].map((score) => {
    const count = d.counts[String(score)] ?? 0;
    return { score, count, percent: n ? Math.round((100 * count) / n) : 0 };
  });
}

export function segmentRows(segments: Record<string, Record<string, SurveyGroup>>, attribute: string): [string, SurveyGroup][] {
  return Object.entries(segments[attribute] ?? {}).sort((a, b) => b[1].n - a[1].n || a[0].localeCompare(b[0]));
}

export function citedFindings(ids: string[], findings: SurveyFinding[]): SurveyFinding[] {
  const byId = new Map(findings.map((f) => [f.id, f]));
  return ids.map((id) => byId.get(id)).filter((f): f is SurveyFinding => f !== undefined);
}

export function artifactMime(name: string): string {
  if (name.endsWith(".json")) return "application/json";
  if (name.endsWith(".yaml")) return "application/yaml";
  return "text/markdown";
}
