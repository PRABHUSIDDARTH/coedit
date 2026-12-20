"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForgotPassword } from "@/api/auth";
import { ApiError } from "@/api/client";
import { Field } from "@/components/auth/field";
import { Button } from "@/components/ui/button";
import { useMounted } from "@/hooks/use-mounted";

const SENT = "If that address has an account, we've sent a link.";

export function ForgotForm() {
  const forgot = useForgotPassword();
  const ready = useMounted();
  const [error, setError] = useState<string>();
  const [limited, setLimited] = useState<string>();
  const [sent, setSent] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const email = String(new FormData(e.currentTarget).get("email") ?? "").trim();
    setLimited(undefined);
    if (!/^\S+@\S+\.\S+$/.test(email)) { setError("Enter an email like name@company.com."); return; }
    setError(undefined);
    try {
      await forgot.mutateAsync({ email });
    } catch (err) {
      // Only the rate limit is allowed to differ: it does not depend on whether the account exists.
      if (err instanceof ApiError && err.status === 429) { setLimited(err.message); return; }
    }
    setSent(true);
  }

  return (
    <div className="w-full max-w-sm">
      <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">Reset your password</h1>
      <p className="mt-2 text-sm text-ink-2">Enter the email you signed up with and we&apos;ll send a link that works for an hour.</p>
      {sent ? (
        <p role="status" className="mt-8 rounded-lg border border-border bg-panel p-4 text-sm text-ink">{SENT}</p>
      ) : (
        <form method="post" onSubmit={onSubmit} noValidate className="mt-8 space-y-4">
          <Field id="email" label="Email" type="email" autoComplete="email" placeholder="name@company.com" error={error} />
          {limited && <p role="alert" className="text-sm text-danger">{limited}</p>}
          <Button type="submit" disabled={forgot.isPending || !ready} className="h-10 w-full bg-tidal text-on-fill hover:opacity-90">
            {forgot.isPending && <Loader2 className="animate-spin" aria-hidden />}
            {forgot.isPending ? "Working…" : "Send reset link"}
          </Button>
        </form>
      )}
      <p className="mt-6 text-sm text-ink-2"><Link href="/login" className="font-medium text-azure underline-offset-4 hover:underline">Back to sign in</Link></p>
    </div>
  );
}
