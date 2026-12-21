"use client";

import { toast } from "sonner";
import { useAuthConfig, useMe, useResendVerification } from "@/api/auth";
import { ApiError } from "@/api/client";
import { Button } from "@/components/ui/button";

/** Shown above the app until the signed-in user has opened the link in their verification mail. */
export function VerifyBanner() {
  const me = useMe();
  const resend = useResendVerification();
  const mail = useAuthConfig(true).data?.mail_enabled;
  // No banner unless a link really went out: without a mailer nothing was sent.
  if (!me.data || me.data.email_verified || !mail) return null;
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border bg-raised px-4 py-2 text-sm text-ink">
      <span>Verify your email to create and share. We sent a link to <strong className="font-medium">{me.data.email}</strong>.</span>
      <Button
        type="button" variant="outline" size="sm" disabled={resend.isPending}
        onClick={() => resend.mutate(undefined, {
          onSuccess: () => toast.success("Verification email sent"),
          onError: (err) => toast.error(err instanceof ApiError ? err.message : "Couldn't send the email. Try again in a moment."),
        })}
      >
        Resend email
      </Button>
    </div>
  );
}
