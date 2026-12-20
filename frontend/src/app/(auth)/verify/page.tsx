import type { Metadata } from "next";
import { VerifyEmail } from "@/components/auth/verify-email";

export const metadata: Metadata = { title: "Verify your email", referrer: "no-referrer", robots: { index: false, follow: false } };
export default function VerifyPage() { return <VerifyEmail />; }
