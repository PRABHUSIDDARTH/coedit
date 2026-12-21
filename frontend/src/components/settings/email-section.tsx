"use client";

import { useState } from "react";
import { useAuthConfig, useMe, useRequestEmailChange } from "@/api/auth";
import { ApiError } from "@/api/client";
import { Field } from "@/components/auth/field";
import { Button } from "@/components/ui/button";

export function EmailSection() {
  const me = useMe();
  const request = useRequestEmailChange();
  const mail = useAuthConfig(true).data?.mail_enabled;
  const [errors, setErrors] = useState<{ email?: string; password?: string; form?: string }>({});
  const [pending, setPending] = useState<string>();

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const email = String(f.get("new_email") ?? "").trim();
    const password = String(f.get("current_password") ?? "");
    const found: typeof errors = {};
    if (!/^\S+@\S+\.\S+$/.test(email)) found.email = "Enter an email like name@company.com.";
    if (!password) found.password = "Enter your password to confirm.";
    setErrors(found);
    if (found.email || found.password) return;
    try {
      await request.mutateAsync({ new_email: email, current_password: password });
    } catch (err) {
      setErrors({ form: err instanceof ApiError ? err.message : "Coedit couldn't reach the server. Try again in a moment." });
      return;
    }
    form.reset();
    setPending(email);
  }

  return (
    <div className="max-w-md space-y-4">
      <div className="space-y-1"><p className="text-xs text-ink-3">Email</p><p className="text-sm text-ink">{me.data?.email ?? "…"}</p></div>
      {!mail ? (
        <p className="text-sm text-ink-3">Changing your email needs outgoing mail, which this server doesn&apos;t have set up.</p>
      ) : (
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <Field id="new_email" label="New email" type="email" autoComplete="email" error={errors.email} />
        <Field id="current_password" label="Your password" type="password" autoComplete="current-password" error={errors.password} />
        {errors.form && <p role="alert" className="text-sm text-danger">{errors.form}</p>}
        <Button type="submit" disabled={request.isPending}>Change email</Button>
      </form>
      )}
      {pending && (
        <p role="status" className="rounded-lg border border-border bg-panel p-3 text-sm text-ink">
          If {pending} can be used, we&apos;ve sent it a link. Your email stays the same until you open it.
        </p>
      )}
    </div>
  );
}
