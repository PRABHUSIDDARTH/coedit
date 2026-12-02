import type { AskConsent } from "@/api/rag";

/** The server enforces consent; this only decides whether to show the notice first. Unknown
 * (not loaded yet, or the request failed) shows nothing: the server then refuses and says why. */
export function needsAskConsent(info: AskConsent | undefined): boolean {
  return !!info && info.required && !info.consented && !!info.notice;
}
