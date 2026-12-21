"use client";

import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { takeTokenFromUrl } from "@/components/auth/token-from-url";

type State = "working" | "done" | "failed";

/** A page that opens with a mailed link: takes the token out of the address, calls `run` once and
 * says how it went. The call happens once even under React strict mode (the token is single use). */
export function TokenPage({ run, working, done, failed, cta }: { run: (token: string) => Promise<unknown>; working: string; done: string; failed: string; cta: { href: string; label: string } }) {
  const [state, setState] = useState<State>("working");
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const token = takeTokenFromUrl();
    // Without a token there is nothing to call: fail through the same async path as a refused call.
    (token ? run(token) : Promise.reject(new Error("no token"))).then(() => setState("done"), () => setState("failed"));
  }, [run]);

  return (
    <div className="w-full max-w-sm" role="status" aria-live="polite">
      {state === "working" && <p className="flex items-center gap-2 text-sm text-ink-2"><Loader2 className="size-4 animate-spin" aria-hidden />{working}</p>}
      {state === "done" && <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">{done}</h1>}
      {state === "failed" && <h1 className="font-display text-2xl font-semibold tracking-tight text-ink">{failed}</h1>}
      {state !== "working" && <p className="mt-6 text-sm"><Link href={cta.href} className="font-medium text-azure underline-offset-4 hover:underline">{cta.label}</Link></p>}
    </div>
  );
}
