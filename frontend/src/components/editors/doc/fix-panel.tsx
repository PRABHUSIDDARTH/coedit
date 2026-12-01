/** The side panel of "Fix mistakes". Everything from the model is shown as plain text. */
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { canAccept, type Decision, type FixItem } from "@/lib/fix";
import { providerLabel } from "@/lib/providers";

export type FixState =
  | { phase: "loading" }
  | { phase: "error"; message: string }
  | { phase: "ready"; items: FixItem[]; model: string | null; truncated: boolean; sentTo?: string | null };

const DECIDED: Record<Exclude<Decision, "open">, string> = {
  accepted: "Accepted",
  rejected: "Rejected",
  skipped: "Skipped: the text has changed",
};

/** Shown before the first check (under the toolbar) and in the panel. It is a notice, not a
 * consent step: there is no consent screen yet. */
export function FixNotice({ provider, className = "" }: { provider: string | null; className?: string }) {
  if (!provider) return null;
  return (
    <p className={`break-words text-xs text-ink-2 ${className}`}>
      Fix mistakes sends this document&apos;s text to {providerLabel(provider)}, using your API key. Only the first 4,000 characters are sent.
    </p>
  );
}

interface Props {
  state: FixState;
  /** The provider the text goes to; null = a self-hosted model. */
  provider: string | null;
  notice: string;
  onAccept: (id: string) => void;
  onReject: (id: string) => void;
  onAcceptAll: () => void;
  onRetry: () => void;
  onClose: () => void;
}

export function FixPanel({ state, provider, notice, onAccept, onReject, onAcceptAll, onRetry, onClose }: Props) {
  return (
    <aside aria-label="Fix mistakes" className="fixed inset-y-0 right-0 z-40 flex w-full min-w-0 flex-col border-l border-border bg-raised shadow-xl sm:w-96 xl:static xl:z-auto xl:shrink-0 xl:shadow-none">
      <div className="flex items-center gap-2 border-b border-border px-4 py-2">
        <h2 className="mr-auto text-sm font-semibold text-ink">Fix mistakes</h2>
        <Button size="sm" variant="ghost" onClick={onClose} aria-label="Close Fix mistakes"><X /></Button>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        <FixNotice provider={provider} />
        {state.phase === "loading" && <p role="status" className="animate-pulse text-sm text-ink-2">Checking the document…</p>}
        {state.phase === "error" && (
          <>
            <p role="alert" className="break-words rounded-lg border border-warning bg-warning/15 px-3 py-2 text-sm text-ink">{state.message}</p>
            <Button size="sm" variant="outline" onClick={onRetry}>Try again</Button>
          </>
        )}
        {state.phase === "ready" && <Results {...state} onAccept={onAccept} onReject={onReject} onAcceptAll={onAcceptAll} onRetry={onRetry} />}
        <p role="status" className="break-words text-sm text-warning empty:hidden">{notice}</p>
      </div>
    </aside>
  );
}

function Results({ items, model, truncated, sentTo, onAccept, onReject, onAcceptAll, onRetry }: Extract<FixState, { phase: "ready" }> & Pick<Props, "onAccept" | "onReject" | "onAcceptAll" | "onRetry">) {
  return (
    <>
      {model && <p className="break-words text-xs text-ink-3">Suggested by {model}. Check each one: suggestions can be wrong.</p>}
      {sentTo && <p className="text-xs text-ink-3">The text was sent to {providerLabel(sentTo)}.</p>}
      {truncated && <p className="rounded-lg border border-border bg-panel px-3 py-2 text-xs text-ink-2">The document is long. Only the first part was checked.</p>}
      {items.length === 0 && <p className="text-sm text-ink-2">{model ? "No changes suggested." : "There is no text to check yet."}</p>}
      {items.some(canAccept) && <Button size="sm" onClick={onAcceptAll}>Accept all</Button>}
      <ul className="space-y-3">
        {items.map((item) => (
          <li key={item.id} className="min-w-0 rounded-lg border border-border bg-panel p-3 text-sm">
            <p className="whitespace-pre-wrap break-words text-ink-2 line-through [overflow-wrap:anywhere]"><span className="sr-only">Original: </span>{item.original}</p>
            <p className="whitespace-pre-wrap break-words font-medium text-ink [overflow-wrap:anywhere]"><span className="sr-only">Replacement: </span>{item.replacement || <em className="font-normal text-ink-3">(delete)</em>}</p>
            <p className="mt-1 break-words text-xs text-ink-3 [overflow-wrap:anywhere]">{item.reason}</p>
            {item.decision !== "open" && <p className="mt-2 text-xs font-medium text-ink-2">{DECIDED[item.decision]}</p>}
            {item.decision === "open" && item.status === "ambiguous" && <p className="mt-2 text-xs text-warning">Cannot be applied for you: this text is not in the document exactly once, on one line, in the part that was checked.</p>}
            {item.decision === "open" && (
              <div className="mt-2 flex flex-wrap gap-2">
                {canAccept(item) && <Button size="sm" onClick={() => onAccept(item.id)}>Accept</Button>}
                <Button size="sm" variant="outline" onClick={() => onReject(item.id)}>Reject</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <Button size="sm" variant="ghost" onClick={onRetry}>Check again</Button>
    </>
  );
}
