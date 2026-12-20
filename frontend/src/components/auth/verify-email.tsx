"use client";

import { useVerifyEmail } from "@/api/auth";
import { TokenPage } from "@/components/auth/token-page";

export function VerifyEmail() {
  const verify = useVerifyEmail();
  return <TokenPage run={verify.mutateAsync} working="Checking your link…" done="Your email is verified" failed="This link is invalid or has expired" cta={{ href: "/app", label: "Continue to Coedit" }} />;
}
