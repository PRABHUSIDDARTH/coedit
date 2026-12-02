/** Asked before the first time text goes to a provider, and again when the notice changes. The
 * API enforces it: this dialog is only how a user answers. */
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { CouncilConfig, FixNoticeInfo } from "@/api/council";

export function needsConsent(config: Pick<CouncilConfig, "fix_consent_required" | "fix_consented" | "fix_notice"> | undefined): boolean {
  return !!config?.fix_notice && config.fix_consent_required && !config.fix_consented;
}

interface Props {
  notice: FixNoticeInfo;
  busy: boolean;
  error: string;
  onAgree: () => void;
  onCancel: () => void;
  /** The agree button's words. Fix mistakes: "Agree and check". */
  agreeLabel?: string;
}

export function ConsentBody({ notice, busy, error, onAgree, onCancel, agreeLabel = "Agree and check" }: Props) {
  return (
    <div className="space-y-3">
      <p className="break-words text-sm text-ink">{notice.text}</p>
      <p className="text-xs text-ink-2">Your agreement is recorded with the date. You are asked again if this notice changes. If you cancel, nothing is sent.</p>
      {error && <p role="alert" className="break-words text-sm text-danger">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="outline" onClick={onCancel}>Cancel</Button>
        <Button onClick={onAgree} disabled={busy}>{busy ? "Saving…" : agreeLabel}</Button>
      </div>
    </div>
  );
}

export function FixConsentDialog({ open, ...body }: Props & { open: boolean }) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && body.onCancel()}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader><DialogTitle>Send this text to a provider?</DialogTitle></DialogHeader>
        <ConsentBody {...body} />
      </DialogContent>
    </Dialog>
  );
}
