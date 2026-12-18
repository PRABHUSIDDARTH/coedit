"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useReducer, useState } from "react";
import { ApiError } from "@/api/client";
import { useCouncilConfig } from "@/api/council";
import { askConsent, askWorkspace, giveAskConsent, MAX_QUESTION } from "@/api/rag";
import type { FileEntry, Workspace } from "@/api/workspaces";
import { ConsentBody } from "@/components/editors/doc/fix-consent";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { useCurrentWorkspace } from "@/hooks/use-workspace";
import { needsAskConsent } from "./ask-consent";
import { emptySession, sessionReducer } from "./ask-session";
import { Exchange } from "./ask-view";

/** While the panel is open, membership and the file list are re-read this often, so that
 * removed access takes the answers off the screen. */
const RECHECK_MS = 10_000;

/** "Ask the workspace", about the workspace being viewed. */
export function AskPanel() {
  const config = useCouncilConfig();
  const { current, tree } = useCurrentWorkspace();
  if (!config.data?.rag_available || !current) return null;
  // keyed: another workspace gets a new session, and a reply still on its way is dropped
  return <WorkspaceAsk key={current.id} workspace={current} files={tree.data?.files} />;
}

function WorkspaceAsk({ workspace, files }: { workspace: Workspace; files: FileEntry[] | undefined }) {
  const queries = useQueryClient();
  const [open, setOpen] = useState(false);
  const [session, dispatch] = useReducer(sessionReducer, emptySession);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const consent = useQuery({ queryKey: ["ask-consent", workspace.id], queryFn: () => askConsent(workspace.id), enabled: open });
  const [noticeOpen, setNoticeOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [noticeError, setNoticeError] = useState("");

  const fileIds = files?.map((f) => f.id).sort().join(" ");
  useEffect(() => {
    if (fileIds !== undefined) dispatch({ type: "files", ids: fileIds ? fileIds.split(" ") : [] });
  }, [fileIds]);

  useEffect(() => {
    if (!open) return;
    const recheck = () => {
      void queries.invalidateQueries({ queryKey: ["workspaces"] });
      void queries.invalidateQueries({ queryKey: ["tree", workspace.id] });
    };
    recheck();
    const timer = setInterval(recheck, RECHECK_MS);
    return () => clearInterval(timer);
  }, [open, queries, workspace.id]);

  const ask = async (asked: string) => {
    setBusy(true);
    dispatch({ type: "asked" });
    try {
      const result = await askWorkspace(workspace.id, asked);
      dispatch({ type: "answered", turn: { question: asked, result } });
      setQuestion("");
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      dispatch({ type: "failed", status, message: e instanceof Error ? e.message : "The question could not be answered" });
      if (status === 403 || status === 404) void queries.invalidateQueries({ queryKey: ["workspaces"] });
      if (status === 409) void consent.refetch(); // e.g. the notice changed: show it on the next try
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const asked = question.trim();
    if (!asked || busy) return;
    if (needsAskConsent(consent.data)) {
      setNoticeError("");
      setNoticeOpen(true); // nothing is sent until the user agrees
      return;
    }
    void ask(asked);
  };

  const agree = async () => {
    const notice = consent.data?.notice;
    if (!notice) return;
    setSaving(true);
    setNoticeError("");
    try {
      await giveAskConsent(notice);
      setNoticeOpen(false);
      void ask(question.trim());
    } catch (e) {
      setNoticeError(e instanceof Error ? e.message : "Your answer could not be saved.");
    } finally {
      setSaving(false);
      void consent.refetch(); // the notice may be a newer one by now
    }
  };

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button className="fixed bottom-4 right-4 z-40" variant="outline" title={`Ask about ${workspace.name}`}>Ask workspace</Button>
      </SheetTrigger>
      <SheetContent className="flex w-full flex-col sm:max-w-md">
        <SheetHeader>
          <SheetTitle>Ask {workspace.name}</SheetTitle>
          <SheetDescription>Answers come from documents, sheets and comments you can read, with sources. Check them.</SheetDescription>
        </SheetHeader>
        <div className="flex min-h-0 flex-1 flex-col gap-3 px-4 pb-4">
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto" aria-live="polite">
            {session.turns.map((turn, i) => <Exchange key={i} {...turn} />)}
            {busy && <p className="text-sm text-muted-foreground">Searching…</p>}
            {session.error && <p role="alert" className="text-sm text-destructive">{session.error}</p>}
          </div>
          <form onSubmit={submit} className="flex gap-2">
            <Input aria-label="Question" value={question} maxLength={MAX_QUESTION} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about this workspace" />
            <Button type="submit" disabled={busy || !question.trim()}>Ask</Button>
          </form>
        </div>
      </SheetContent>
      <Dialog open={noticeOpen && !!consent.data?.notice} onOpenChange={(next) => !next && setNoticeOpen(false)}>
        <DialogContent aria-describedby={undefined}>
          <DialogHeader><DialogTitle>Send workspace text to a provider?</DialogTitle></DialogHeader>
          {consent.data?.notice && (
            <ConsentBody notice={consent.data.notice} busy={saving} error={noticeError} agreeLabel="Agree and ask" onAgree={() => void agree()} onCancel={() => setNoticeOpen(false)} />
          )}
        </DialogContent>
      </Dialog>
    </Sheet>
  );
}
