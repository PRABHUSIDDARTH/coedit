/** Founder-survey logic the screens share. No React here, so it can be tested directly. */

import type { RunStatus, SurveyDistribution, SurveyFinding, SurveyGroup, SurveyProgress } from "@/api/council";

/** Must be visible on every results screen; the API puts the same line in every export. */
export const SURVEY_LABEL = "Simulated respondents - hypotheses to test, not market evidence";

/** Shown above the per-budget and per-pain tables. */
export const ECHO_LABEL = "These differ because the personas were given different budgets, not because the model learned anything about real users.";

export const SINGLE_MODEL_TEXT = "Single underlying model: every seat is the same model, sampled differently. This is not a multi-model debate.";

/** Code order: the API stores objects as JSONB, which does not keep the order of keys. */
export const PAY_BANDS = ["nothing", "under_10", "10_to_29", "30_to_99", "100_or_more"] as const;

export const SURVEY_N_CHOICES = [50, 200, 500, 1000];

export const PAY_LABEL: Record<string, string> = {
  nothing: "Nothing",
  under_10: "Under $10",
  "10_to_29": "$10 to $29",
  "30_to_99": "$30 to $99",
  "100_or_more": "$100 or more",
};

export const clampN = (n: number, max: number): number => (Number.isFinite(n) ? Math.min(max, Math.max(1, Math.round(n))) : 1);

/** Your own seat answers the respondents in batches of this many (one call per batch). */
export const SEAT_BATCH = 20;
export const SEAT_N_CHOICES = [200, 1000, 3000, 5000];

export interface RespondentSeat { seat: string; capUsd: string }
export interface SurveyBody { n: number; seed?: number; respondent_seat?: string; batch_size?: number; respondent_cost_cap_usd?: string }

/** The `survey` object of a start request. An empty or unusable seed lets the server pick one. */
export function surveyRequest(n: number, seed: string, respondent?: RespondentSeat): SurveyBody {
  const text = seed.trim();
  const base: SurveyBody = /^\d{1,9}$/.test(text) ? { n, seed: Number(text) } : { n };
  return respondent?.seat ? { ...base, respondent_seat: respondent.seat, batch_size: SEAT_BATCH, respondent_cost_cap_usd: respondent.capUsd } : base;
}

/** Why a seat survey cannot start yet, or null. The server checks the estimate again. */
export function seatSurveyProblem(seat: string, capUsd: string, estimateUsd: string | undefined): string | null {
  if (!seat) return null;
  const cap = Number(capUsd);
  if (!Number.isFinite(cap) || cap <= 0) return "Set a spend cap for the survey.";
  if (estimateUsd !== undefined && Number(estimateUsd) > cap) return `This survey would cost about $${Number(estimateUsd).toFixed(2)}, over your cap of $${cap.toFixed(2)}. Lower N, use a cheaper model, or raise the cap.`;
  return null;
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

export const percent = (share: number | undefined): string => `${Math.round(100 * (share ?? 0))}%`;

/** The pay bands, always all five and always in band order. */
export function payRows(wouldPay: Record<string, number>, n: number): { band: string; label: string; count: number; percent: number }[] {
  return PAY_BANDS.map((band) => {
    const count = wouldPay[band] ?? 0;
    return { band, label: PAY_LABEL[band] ?? band, count, percent: n ? Math.round((100 * count) / n) : 0 };
  });
}

export const NO_CHANGE_TEXT = "The survey did not change the plan. No patch could be applied, so the plan is exactly as you wrote it.";

/** Shown next to the segment and echo tables. */
export const ASSIGNED_NOTE = "Every persona attribute (pain, budget, role and the rest) was assigned by the sampler. Differences between these groups are shown here, but a plan patch cannot cite them.";

const REJECT_TEXT: Record<string, string> = {
  not_a_patch: "not a patch",
  unknown_op: "unknown operation",
  no_find: "no text to find",
  no_text: "no new text",
  find_not_in_plan: "the text to find is not in the plan",
  find_not_unique: "the text to find is in the plan more than once",
  find_not_whole_sentences: "the text to find is not whole sentences",
  insert_not_at_sentence_end: "the insertion point is not at the end of a sentence",
  text_not_whole_sentences: "the new text is not whole sentences",
  breaks_sentences: "the result would break a sentence, punctuation, spacing or line",
  no_op: "the new text only changes case, spacing or punctuation",
  near_duplicate: "the new text nearly repeats a sentence of the plan",
  text_already_in_plan: "the added text is already in the plan",
  overlaps_earlier_patch: "overlaps an earlier patch",
  no_finding_ids: "cites no finding",
  unknown_finding: "cites a finding that does not exist",
  assigned_attribute_finding: "cites a finding about an attribute the sampler assigned",
  finding_below_threshold: "cites a finding too few respondents raised",
};
export const STAGE_SEAT_NOTE =
  "This seat does revision, contracts and architecture only: no drafts, critiques, final files or respondents. The whole run is then capped at $1.00, counted with the prices you typed for the seat, and the spend is shown on the run.";

/** The stage seat to send: the picked one while it is still a seat in the form. */
export const stageSeatChoice = (picked: string, seatIds: string[]): string => (seatIds.includes(picked) ? picked : "");

/** The header mark the server puts on a file that a later pass did not replace. */
export const isEarlierFile = (content: string): boolean => content.slice(0, 600).includes("EARLIER FILE: ");

export const rerunLabel = (failedStage: string | null): string => (failedStage ? `Resume from ${failedStage}` : "Re-run the stages after the survey");

/** What the re-run button will do; `resume` is empty for a run that is not partial. */
export const rerunNote = (resume: string[]): string =>
  (resume.length
    ? `Runs only: ${resume.join(", ")}. The revised plan and everything already made are kept.`
    : "Revision, contracts, drafts, critiques, the final files and architecture run again; a file that is not replaced is kept and marked.") +
  " No respondent is asked. Keep your own seats filled in on the left: their keys are not stored.";

export const rejectReason = (code: string): string => REJECT_TEXT[code] ?? code.replace(/_/g, " ");

export function rejectedText(byReason: Record<string, number>): string {
  const parts = Object.entries(byReason).map(([code, count]) => ({ text: rejectReason(code), count })).sort((a, b) => b.count - a.count || a.text.localeCompare(b.text));
  const total = parts.reduce((sum, p) => sum + p.count, 0);
  return total ? `${total} ${total === 1 ? "patch" : "patches"} rejected: ${parts.map((p) => `${p.text} (${p.count})`).join("; ")}` : "";
}

/** Fixed row order for the bands. The API's objects come from JSONB, which does not keep key order. */
export const BAND_ORDER: Record<string, string[]> = {
  budget_band: ["no budget", "low", "medium", "high"], // "no budget" is the "none" band
  pain_severity: ["none", "mild", "moderate", "severe"],
};

/** Known bands in order, then any value a custom weighting added, alphabetically. */
export function bandRows<T>(rows: Record<string, T>, attribute: string): [string, T][] {
  const order = BAND_ORDER[attribute] ?? [];
  const rank = (name: string) => (order.includes(name) ? order.indexOf(name) : order.length);
  return Object.entries(rows).sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b));
}

/** Segment rows: bands in band order, other attributes largest group first. */
export function orderedSegmentRows(segments: Record<string, Record<string, SurveyGroup>>, attribute: string): [string, SurveyGroup][] {
  return BAND_ORDER[attribute] ? bandRows(segments[attribute] ?? {}, attribute) : segmentRows(segments, attribute);
}

/** Dealbreaker columns: the commonest over all rows first, "other" always last. */
export function dealColumns(rows: { n: number; dealbreakers: Record<string, number> }[]): string[] {
  const totals = new Map<string, number>();
  for (const row of rows) for (const [label, share] of Object.entries(row.dealbreakers)) totals.set(label, (totals.get(label) ?? 0) + Math.round(share * row.n));
  return [...totals.keys()].sort((a, b) => Number(a === "other") - Number(b === "other") || (totals.get(b) ?? 0) - (totals.get(a) ?? 0) || a.localeCompare(b));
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
