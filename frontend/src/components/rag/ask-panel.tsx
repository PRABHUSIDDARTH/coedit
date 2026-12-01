"use client";

import { useState } from "react";
import { useCouncilConfig } from "@/api/council";
import { askWorkspace, MAX_QUESTION, type AskResult } from "@/api/rag";
import { useWorkspaces } from "@/api/workspaces";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Exchange } from "./ask-view";

interface Turn {
  question: string;
  result: AskResult;
}

/**
 * "Ask the workspace". The history lives only in this component: it is not stored, so it does
 * not outlive the page for another account or after access is removed.
 */
export function AskPanel() {
  const config = useCouncilConfig();
  const workspaces = useWorkspaces();
  const [chosen, setChosen] = useState("");
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Record<string, Turn[]>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const list = workspaces.data ?? [];
  const workspaceId = list.some((w) => w.id === chosen) ? chosen : (list[0]?.id ?? "");
  if (!config.data?.rag_available || !workspaceId) return null;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const asked = question.trim();
    if (!asked || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await askWorkspace(workspaceId, asked);
      setTurns((all) => ({ ...all, [workspaceId]: [...(all[workspaceId] ?? []), { question: asked, result }] }));
      setQuestion("");
    } catch (e) {
      // a refused request also hides what was shown: access may have been removed
      setTurns((all) => ({ ...all, [workspaceId]: [] }));
      setError(e instanceof Error ? e.message : "The question could not be answered");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button className="fixed bottom-4 right-4 z-40" variant="outline">Ask workspace</Button>
      </SheetTrigger>
      <SheetContent className="flex w-full flex-col sm:max-w-md">
        <SheetHeader>
          <SheetTitle>Ask the workspace</SheetTitle>
          <SheetDescription>Answers come from documents, sheets and comments you can read, with sources. Check them.</SheetDescription>
        </SheetHeader>
        <div className="flex min-h-0 flex-1 flex-col gap-3 px-4 pb-4">
          <label className="text-sm">
            Workspace
            <select className="ml-2 rounded-md border bg-background p-1" value={workspaceId} onChange={(e) => { setChosen(e.target.value); setError(""); }}>
              {list.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </label>
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto" aria-live="polite">
            {(turns[workspaceId] ?? []).map((turn, i) => <Exchange key={i} {...turn} />)}
            {busy && <p className="text-sm text-muted-foreground">Searching…</p>}
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          </div>
          <form onSubmit={submit} className="flex gap-2">
            <Input aria-label="Question" value={question} maxLength={MAX_QUESTION} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about this workspace" />
            <Button type="submit" disabled={busy || !question.trim()}>Ask</Button>
          </form>
        </div>
      </SheetContent>
    </Sheet>
  );
}
