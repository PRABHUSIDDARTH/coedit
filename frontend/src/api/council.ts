import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

export type Provider = "anthropic" | "openai" | "google";
export type ProviderMode = "live" | "demo" | "missing";
export type RunStatus = "queued" | "surveying" | "revising" | "contracting" | "drafting" | "critiquing" | "synthesizing" | "done" | "failed" | "capped" | "cancelled";

export const PROVIDERS: Provider[] = ["anthropic", "openai", "google"];
export const PROVIDER_LABEL: Record<Provider, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  google: "Google",
};
const TERMINAL: RunStatus[] = ["done", "failed", "capped", "cancelled"];
export const isActive = (status: RunStatus) => !TERMINAL.includes(status);

export interface StoredKey {
  provider: Provider;
  last4: string;
  masked: string;
  created_at: string;
  rotated_at: string | null;
  last_used_at: string | null;
  use_count: number;
  /** Only in the reply to a save: the provider accepted the key, or could not be asked. */
  check?: "valid" | "unverified" | null;
}

export interface Preset {
  id: string;
  label: string;
  base_url: string;
  needs_key: boolean;
}

/** Display name of a seat: a built-in provider's label, or the id the user gave a custom seat. */
export const seatLabel = (id: string): string => PROVIDER_LABEL[id as Provider] ?? id;

export interface FixNoticeInfo {
  provider: string;
  version: number;
  text: string;
}

export interface CouncilConfig {
  providers: { provider: Provider; mode: ProviderMode; model: string }[];
  presets: Preset[];
  allow_local_providers: boolean;
  max_token_cap: number;
  max_cost_cap_usd: string;
  /** False when the server has no DOCLM_URL: the founder-survey step is then hidden. */
  survey_available: boolean;
  /** "Fix mistakes" has a backend: the button in documents. */
  fix_available: boolean;
  /** The provider "Fix mistakes" sends text to, which the editor must say; null = docLM or off. */
  fix_provider: string | null;
  /** The server's notice for that provider: show its text, and send its version with consent. */
  fix_notice: FixNoticeInfo | null;
  /** Production: nothing is sent without this user's stored consent to the current notice. */
  fix_consent_required: boolean;
  fix_consented: boolean;
  /** False when the server has no RAG_EMBED_DIR: the "Ask workspace" button is then hidden. */
  rag_available: boolean;
  survey_default_n: number;
  survey_max_n: number;
  /** Largest N when your own seat answers the respondents (batched, with its own spend cap). */
  survey_max_n_seat: number;
  survey_default_batch: number;
  max_survey_cost_cap_usd: string;
}

export interface RunStep {
  stage: "draft" | "critique" | "synthesis" | "revision" | "contracts" | "architecture";
  provider: string; // a built-in provider or a custom seat id
  model: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
  ok: boolean;
  error: string | null;
  scores: Record<string, number> | null;
  /** The seat's time limit per attempt; null if the call was not made. */
  timeout_seconds: number | null;
  /** Requests the client library repeated by itself; null where that cannot be counted. */
  sdk_retries: number | null;
  /** Why this call repeats an earlier one. */
  retry_of: string | null;
}

export interface Run {
  id: string;
  output_folder_id: string | null;
  synth_provider: string;
  status: RunStatus;
  token_cap: number;
  cost_cap_usd: string;
  tokens_used: number;
  cost_usd: string;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  steps: RunStep[];
  /** One line per failed step, e.g. a critique whose scores could not be read. */
  report: string[];
  /** The run began with a founder survey. */
  has_survey: boolean;
  /** Every seat is one underlying model, so this is not a multi-model debate. */
  single_model: boolean;
  timeouts: number;
  retries: number;
  /** A survey run that ended with something missing; what it made is kept. */
  partial: boolean;
  failed_stage: string | null;
  resume_stages: string[];
}

/** An OpenAI-compatible seat as the API takes it. Prices are USD per million tokens (0 = free or local). */
export interface SeatRequest {
  id: string;
  preset: string | null;
  base_url: string | null;
  model: string;
  price_in: string;
  price_out: string;
  token_cap: number;
  api_key: string | null;
  /** Per attempt, 10 to 900; null = 300 for a local server, 110 for any other. */
  timeout_seconds: number | null;
}

export interface ModelList {
  ok: boolean;
  models: string[];
  source: "models" | "ollama-tags" | "none";
  error: string | null;
}

export interface RunRequest {
  brief: string;
  output_folder_id: string | null;
  synth_provider: string;
  seats?: SeatRequest[];
  token_cap: number;
  cost_cap_usd: string;
  /** Run a founder survey first. Left out = the council runs on the brief as written. */
  survey?: { n: number; seed?: number; respondent_seat?: string; batch_size?: number; respondent_cost_cap_usd?: string };
  /** Survey runs only: a seat for revision, contracts and architecture only; caps the run at $1. */
  stage_seat?: string;
}

export function useCouncilConfig() {
  return useQuery({ queryKey: ["council-config"], queryFn: () => api<CouncilConfig>("/council/config") });
}

export interface SurveyEstimate {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
  max_cost_cap_usd: string;
  note: string;
}

export interface EstimateQuery { model: string; n: number; batchSize: number; briefChars: number; priceIn?: string; priceOut?: string }

/** What a survey answered by your own model would roughly cost. Sends nothing to a provider. */
export function useSurveyEstimate(workspaceId: string, q: EstimateQuery | null) {
  return useQuery({
    queryKey: ["survey-estimate", workspaceId, q],
    enabled: q !== null && q.model !== "" && q.briefChars > 0,
    queryFn: () => {
      const query = q as EstimateQuery;
      const prices = query.priceIn ? { price_in: query.priceIn, price_out: query.priceOut ?? "0" } : {};
      return api<SurveyEstimate>(`/workspaces/${workspaceId}/council/survey/estimate`, { method: "POST", body: { model: query.model, n: query.n, batch_size: query.batchSize, brief_chars: Math.min(20000, query.briefChars), ...prices } });
    },
  });
}

export function useKeys() {
  return useQuery({ queryKey: ["keys"], queryFn: () => api<StoredKey[]>("/settings/keys") });
}

/** Save (`apiKey` set) or remove (`apiKey` null) the signed-in user's key for one provider. */
export function useKeyChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ provider, apiKey }: { provider: Provider; apiKey: string | null }): Promise<unknown> =>
      apiKey === null
        ? api<void>(`/settings/keys/${provider}`, { method: "DELETE" })
        : api<StoredKey>(`/settings/keys/${provider}`, { method: "PUT", body: { api_key: apiKey } }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["keys"] });
      void qc.invalidateQueries({ queryKey: ["council-config"] });
    },
  });
}

export function useRuns(workspaceId: string) {
  return useQuery({
    queryKey: ["runs", workspaceId],
    queryFn: () => api<Run[]>(`/workspaces/${workspaceId}/council/runs`),
  });
}

/** One run with its steps; polls once a second until it reaches a final status. */
export function useRun(runId: string | null) {
  return useQuery({
    queryKey: ["run", runId],
    queryFn: () => api<Run>(`/council/runs/${runId}`),
    enabled: runId !== null,
    refetchInterval: (query) => (query.state.data && !isActive(query.state.data.status) ? false : 1000),
  });
}

export function useStartRun(workspaceId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RunRequest) =>
      api<Run>(`/workspaces/${workspaceId}/council/runs`, { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["runs", workspaceId] }),
  });
}

/** Models a preset / base URL offers (`GET {base}/models`, Ollama's tag list as a fallback). Doubles as "Test connection". */
export function useSeatModels(workspaceId: string) {
  return useMutation({
    mutationFn: (body: { preset: string | null; base_url: string | null; api_key: string | null }) =>
      api<ModelList>(`/workspaces/${workspaceId}/council/models`, { method: "POST", body }),
  });
}

// ---- founder survey (simulated respondents) -------------------------------------------------

export interface SurveyProgress {
  total: number;
  valid: number;
  invalid: number;
  remaining: number;
}

export interface SurveyDistribution {
  counts: Record<string, number>;
  mean: number | null;
}

export interface SurveyGroup {
  n: number;
  problem_severity: SurveyDistribution;
  would_use: SurveyDistribution;
  would_pay: Record<string, number>;
}

export interface SurveyTextGroup {
  label: string;
  count: number;
  share: number;
  examples: string[];
}

export interface SurveyEchoRow {
  n: number;
  would_use: Record<string, number>;
  would_pay: Record<string, number>;
  dealbreakers: Record<string, number>;
}

export interface SurveyStats {
  respondents: {
    requested: number; valid: number; invalid: number; unanswered: number; invalid_reasons: Record<string, number>; distinct_answer_sets: number;
    first_attempt_invalid: number; first_attempt_invalid_rate: number; recovered: number; drop_rate: number; loop_retries: number;
  };
  by_attempt: { first_try: SurveyGroup; recovered: SurveyGroup };
  /** Per budget band and per pain band: shares given back by personas who were told these. */
  echo: Record<string, Record<string, SurveyEchoRow>>;
  overall: SurveyGroup;
  segments: Record<string, Record<string, SurveyGroup>>;
  concerns: SurveyTextGroup[];
  must_haves: SurveyTextGroup[];
  dealbreakers: SurveyTextGroup[];
}

export interface SurveyFinding {
  id: string;
  kind: string;
  summary: string;
  examples?: string[];
}

export interface SurveyPatch {
  op: "replace" | "insert_after" | "delete";
  /** Text of the original plan the patch is anchored to. */
  find: string;
  text: string | null;
  finding_ids: string[];
  rationale: string;
}

export interface Survey {
  label: string;
  run_id: string;
  status: RunStatus;
  error: string | null;
  n: number;
  seed: number;
  concurrency: number;
  progress: SurveyProgress;
  /** The seat that played the respondents (null = the local server) and the spend that took. */
  respondent_seat: string | null;
  respondent_cost_usd: string;
  respondent_cost_cap_usd: string | null;
  respondent_tokens: number;
  stats: SurveyStats | null;
  findings: { findings: SurveyFinding[] } | null;
  original_plan: string;
  revised_plan: string | null;
  diff: { op: "same" | "add" | "del"; text: string }[];
  /** The patches that were applied to make the revised plan. */
  changes: SurveyPatch[] | null;
  rejected_changes: { find: string; reason: string }[] | null;
  rejected_by_reason: Record<string, number>;
  /** Null until the revision stage ran; false when no patch applied. */
  survey_changed_plan: boolean | null;
  can_rerun: boolean;
  /** Files a later pass did not replace; each is marked in its header. */
  earlier_files: string[];
  /** A partial run: the stage that failed and what a re-run will do. */
  failed_stage: string | null;
  resume_stages: string[];
  contract_duplicates_dropped: string[];
  contracts_ok: boolean | null;
  contract_problems: Record<string, string[]> | null;
  architecture_ok: boolean | null;
  architecture_problems: Record<string, string[]> | null;
}

export interface SurveyArtifact {
  name: string;
  content: string;
}

const surveyPath = (workspaceId: string, runId: string) => `/workspaces/${workspaceId}/council/runs/${runId}/survey`;

/** Progress and results; polls once a second while the run is working. */
export function useSurvey(workspaceId: string, runId: string, status: RunStatus) {
  return useQuery({
    queryKey: ["survey", runId, status],
    queryFn: () => api<Survey>(surveyPath(workspaceId, runId)),
    refetchInterval: isActive(status) ? 1000 : false,
  });
}

export function useSurveyArtifacts(workspaceId: string, runId: string, status: RunStatus) {
  return useQuery({
    queryKey: ["survey-artifacts", runId, status],
    queryFn: () => api<{ label: string; artifacts: SurveyArtifact[] }>(`${surveyPath(workspaceId, runId)}/artifacts`),
  });
}

/** Cancel a running survey run, resume a failed or cancelled one, or re-run its later stages
 *  (custom seats are sent again). */
export function useSurveyAction(workspaceId: string, runId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (action: { kind: "cancel" } | { kind: "resume" | "rerun"; seats: SeatRequest[]; stageSeat: string }): Promise<unknown> =>
      api(`${surveyPath(workspaceId, runId)}/${action.kind}`, { method: "POST", body: action.kind === "cancel" ? undefined : { seats: action.seats, stage_seat: action.stageSeat || null } }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["run", runId] });
      void qc.invalidateQueries({ queryKey: ["runs", workspaceId] });
      void qc.invalidateQueries({ queryKey: ["survey", runId] });
      void qc.invalidateQueries({ queryKey: ["survey-artifacts", runId] });
    },
  });
}
