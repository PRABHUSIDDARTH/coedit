"use client";

import { useConfirmEmail } from "@/api/auth";
import { TokenPage } from "@/components/auth/token-page";

export function ConfirmEmail() {
  const confirm = useConfirmEmail();
  return <TokenPage run={confirm.mutateAsync} working="Checking your link…" done="Your email address is changed. Sign in with it again." failed="This link is invalid, has expired or the address is taken" cta={{ href: "/login", label: "Sign in" }} />;
}
