"use client";

import { downloadUrl } from "@/api/workspaces";
import { useCollab, type CollabSession } from "@/lib/collab/session";
import { Present } from "./present";
import { slideFontsClass } from "./fonts";
import { useDeck } from "./use-deck";
import { usePresentSync } from "./use-present-sync";

const imageUrl = (blobId: string) => downloadUrl(blobId, 1);

function Message({ children }: { children: React.ReactNode }) {
  return <div className="fixed inset-0 flex items-center justify-center bg-black text-sm text-white/70" role="status">{children}</div>;
}

function Stage({ session, fileId, from }: { session: CollabSession; fileId: string; from: number }) {
  const { deck, theme } = useDeck(session.doc);
  const exit = () => { end(); window.close(); };
  const { state, setState, end } = usePresentSync({ fileId, slides: deck, start: from, role: "audience", onEnd: () => window.close() });
  if (deck.length === 0) return <Message>This deck has no slides.</Message>;
  return <Present slides={deck} theme={theme} start={from} state={state} onState={setState} onExit={exit} imageUrl={imageUrl} />;
}

/** The audience window: the deck full screen, no app chrome, driven by the presenter's window (and able to drive it back). */
export function AudienceWindow({ fileId, from }: { fileId: string; from: number }) {
  const collab = useCollab(fileId);
  return (
    <div className={slideFontsClass}>
      {collab.error ? <Message>This deck didn&apos;t open.</Message>
        : !collab.session || !collab.synced ? <Message>Opening the presentation…</Message>
        : <Stage session={collab.session} fileId={fileId} from={from} />}
    </div>
  );
}
