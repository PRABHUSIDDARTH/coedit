/** Questions about a workspace: a cited answer, or "not found in this workspace". */
import { api } from "@/api/client";

export interface Citation {
  file_id: string;
  file_name: string;
  chunk_id: string;
  chunk: number;
  kind: "doc" | "sheet" | "comment";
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

export const citationHref = (citation: Pick<Citation, "kind" | "file_id">): string =>
  `/app/${citation.kind === "sheet" ? "sheet" : "doc"}/${encodeURIComponent(citation.file_id)}`;
