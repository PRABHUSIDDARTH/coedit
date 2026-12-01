/** "Fix mistakes": suggestions from docLM or a provider. The API applies nothing; the editor does. */
import { api } from "@/api/client";
import type { FixNoticeInfo } from "@/api/council";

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
  /** Who answered: "docLM" or a provider's id; null when nothing was asked. */
  backend: string | null;
  /** The text was handed to a third-party provider. */
  data_left_system: boolean;
}

/** Records the signed-in user's consent to the notice that was on screen. */
export const giveConsent = (notice: FixNoticeInfo): Promise<unknown> =>
  api("/fix/consent", { method: "POST", body: { provider: notice.provider, notice_version: notice.version } });

/** `noticedProvider`: the provider named by the notice on screen. The server sends nothing to a
 * provider unless this matches its setting, so an old page cannot send text without the notice. */
export const requestFixes = (fileId: string, text: string, noticedProvider: string | null): Promise<FixResult> =>
  api<FixResult>(`/files/${fileId}/fix`, { method: "POST", body: { text, ...(noticedProvider ? { noticed_provider: noticedProvider } : {}) } });
