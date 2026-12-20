"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useResetPassword } from "@/api/auth";
import { ApiError } from "@/api/client";
import { Field } from "@/components/auth/field";
import { takeTokenFromUrl } from "@/components/auth/token-from-url";
import { Button } from "@/components/ui/button";
import { useMounted } from "@/hooks/use-mounted";

export function ResetForm() {
  const router = useRouter();
  const reset = useResetPassword();
  const ready = useMounted();
  const token = useRef<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState<string>();
  const [formError, setFormError] = useState<string>();
  useEffect(() => {
    // Keep the token in memory only; the address bar must not hold it.
    token.current ??= takeTokenFromUrl();
    if (!token.current) setMissing(true);
  }, []);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const password = String(new FormData(e.currentTarget).get("password") ?? "");
    setFormError(undefined);
    if (password.length < 8) { setError("Use at least 8 characters."); return; }
    setError(undefined);
    if (!token.current) { setMissing(true); return; }
    try {
      await reset.mutateAsync({ token: token.current, password });
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Coedit couldn't reach the server. Try again in a moment.");
      return;
    }
    toast.success("Password changed. Sign in with the new one.");
    router.push("/login");
  }

  if (missing) {
    return (
      <div className="w-full max-w-sm">
        <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">This link doesn&apos;t work</h1>
        <p className="mt-2 text-sm text-ink-2">It may be incomplete, used already or expired.</p>
        <p className="mt-6 text-sm"><Link href="/forgot-password" className="font-medium text-azure underline-offset-4 hover:underline">Ask for a new link</Link></p>
      </div>
    );
  }
  return (
    <div className="w-full max-w-sm">
      <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">Choose a new password</h1>
      <p className="mt-2 text-sm text-ink-2">You&apos;ll be signed out everywhere and asked to sign in again.</p>
      <form method="post" onSubmit={onSubmit} noValidate className="mt-8 space-y-4">
        <Field id="password" label="New password" type="password" autoComplete="new-password" error={error} />
        {formError && <p role="alert" className="text-sm text-danger">{formError}</p>}
        <Button type="submit" disabled={reset.isPending || !ready} className="h-10 w-full bg-tidal text-on-fill hover:opacity-90">
          {reset.isPending && <Loader2 className="animate-spin" aria-hidden />}
          {reset.isPending ? "Working…" : "Change password"}
        </Button>
      </form>
    </div>
  );
}
