import type { Metadata } from "next";
import { ResetForm } from "@/components/auth/reset-form";

// The link carries a secret in its query string: keep it out of Referer headers and search results.
export const metadata: Metadata = { title: "Choose a new password", referrer: "no-referrer", robots: { index: false, follow: false } };
export default function ResetPasswordPage() { return <ResetForm />; }
