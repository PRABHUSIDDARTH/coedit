"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useChangePassword } from "@/api/auth";
import { ApiError } from "@/api/client";
import { Field } from "@/components/auth/field";
import { Button } from "@/components/ui/button";

export function PasswordSection() {
  const change = useChangePassword();
  const [errors, setErrors] = useState<{ current?: string; next?: string; form?: string }>({});

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const current = String(f.get("current_password") ?? "");
    const next = String(f.get("new_password") ?? "");
    const found: typeof errors = {};
    if (!current) found.current = "Enter your current password.";
    if (next.length < 8) found.next = "Use at least 8 characters.";
    setErrors(found);
    if (found.current || found.next) return;
    try {
      await change.mutateAsync({ current_password: current, new_password: next });
    } catch (err) {
      setErrors({ form: err instanceof ApiError ? err.message : "Coedit couldn't reach the server. Try again in a moment." });
      return;
    }
    form.reset();
    toast.success("Password changed. Other browsers and devices were signed out.");
  }

  return (
    <form onSubmit={onSubmit} noValidate className="max-w-md space-y-4">
      <Field id="current_password" label="Current password" type="password" autoComplete="current-password" error={errors.current} />
      <Field id="new_password" label="New password" type="password" autoComplete="new-password" error={errors.next} />
      {errors.form && <p role="alert" className="text-sm text-danger">{errors.form}</p>}
      <Button type="submit" disabled={change.isPending}>Change password</Button>
      <p className="text-xs text-ink-3">Changing it signs out every other browser and device.</p>
    </form>
  );
}
