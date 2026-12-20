"use client";

import dynamic from "next/dynamic";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { RequireAuth } from "@/components/app/require-auth";

// The deck editor stack only loads in the browser, like the editor's own route.
const AudienceWindow = dynamic(() => import("@/components/editors/slides/audience-window").then((m) => m.AudienceWindow), { ssr: false });

function Audience() {
  const { id } = useParams<{ id: string }>();
  const from = Number(useSearchParams().get("from"));
  return <AudienceWindow fileId={id} from={Number.isInteger(from) && from >= 0 ? from : 0} />;
}

/** The audience window of a presentation: outside the app shell, so nothing but the slides. */
export default function PresentPage() {
  return <RequireAuth><Suspense fallback={null}><Audience /></Suspense></RequireAuth>;
}
