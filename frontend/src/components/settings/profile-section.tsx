"use client";

import { useState } from "react";
import { toast } from "sonner";
import { useMe, useUpdateProfile } from "@/api/auth";
import { ApiError } from "@/api/client";
import { Field } from "@/components/auth/field";
import { Button } from "@/components/ui/button";

export function ProfileSection() {
  const me = useMe();
  const update = useUpdateProfile();
  const [error, setError] = useState<string>();

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const name = String(new FormData(e.currentTarget).get("display_name") ?? "").trim();
    if (!name) { setError("Enter your name."); return; }
    if (name.length > 80) { setError("Use 80 characters or fewer."); return; }
    setError(undefined);
    try {
      await update.mutateAsync({ display_name: name });
      toast.success("Name updated");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Coedit couldn't reach the server. Try again in a moment.");
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="max-w-md space-y-4">
      <Field id="display_name" label="Name" autoComplete="name" defaultValue={me.data?.display_name ?? ""} key={me.data?.display_name} error={error} />
      <Button type="submit" disabled={update.isPending}>Save name</Button>
    </form>
  );
}
