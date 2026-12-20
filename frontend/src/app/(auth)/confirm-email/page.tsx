import type { Metadata } from "next";
import { ConfirmEmail } from "@/components/auth/confirm-email";

export const metadata: Metadata = { title: "Confirm your new email", referrer: "no-referrer", robots: { index: false, follow: false } };
export default function ConfirmEmailPage() { return <ConfirmEmail />; }
