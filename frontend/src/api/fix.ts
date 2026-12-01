/** "Fix mistakes": suggestions from docLM. The API applies nothing; the editor does. */
import { api } from "@/api/client";

export interface FixChange {
  id: string;
  original: string;
  replacement: string;
  reason: string;
  /** Offsets into the text that was sent. Null when the text cannot be placed. */
  position: { start: number; end: number } | null;
  status: "ok" | "ambiguous";
}

export interface FixResult {
  changes: FixChange[];
  /** Which model answered; null when there was no text to check. */
  model: string | null;
  truncated: boolean;
}

export const requestFixes = (fileId: string, text: string): Promise<FixResult> =>
  api<FixResult>(`/files/${fileId}/fix`, { method: "POST", body: { text } });
