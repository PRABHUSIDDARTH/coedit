/** Questions about a workspace: a cited answer, or "not found in this workspace". */
import { api } from "@/api/client";

export interface Citation {
  file_id: string;
  file_name: string;
  chunk_id: string;
  chunk: number;
  kind: "doc" | "sheet" | "slides" | "comment";
  locator: string;
  quote: string;
}

export interface AskResult {
  found: boolean;
  answer: string;
  reason: "weak_evidence" | "model_said_not_found" | "uncited" | "access_changed" | null;
  citations: Citation[];
  /** Limits of the search, e.g. "document truncated" for a file that is only partly indexed. */
  notes: { file_id: string; file_name: string; note: string }[];
  provider: string | null;
  model: string | null;
  demo: boolean;
}

export const MAX_QUESTION = 1000;

/** Owner only. */
export const setHostedAnswers = (workspaceId: string, on: boolean): Promise<unknown> =>
  api(`/workspaces/${workspaceId}/rag-settings`, { method: "PATCH", body: { hosted_answers: on } });

export const askWorkspace = (workspaceId: string, question: string): Promise<AskResult> =>
  api<AskResult>(`/workspaces/${workspaceId}/ask`, { method: "POST", body: { question } });

/** What to show before the first question. The server owns the text and decides what is required. */
export interface AskConsent {
  required: boolean;
  consented: boolean;
  notice: { provider: string; version: number; text: string } | null;
}

export const askConsent = (workspaceId: string): Promise<AskConsent> => api<AskConsent>(`/workspaces/${workspaceId}/ask-consent`);

/** Records the signed-in user's consent to the notice that was on screen. */
export const giveAskConsent = (notice: NonNullable<AskConsent["notice"]>): Promise<unknown> =>
  api("/rag/consent", { method: "POST", body: { provider: notice.provider, notice_version: notice.version } });

export const citationHref = (citation: Pick<Citation, "kind" | "file_id">): string =>
  `/app/${citation.kind === "sheet" || citation.kind === "slides" ? citation.kind : "doc"}/${encodeURIComponent(citation.file_id)}`;
