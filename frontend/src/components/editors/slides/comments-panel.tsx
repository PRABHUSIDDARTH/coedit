"use client";
import { useState } from "react";
import { SeatAvatar } from "@/components/presence/seat-avatar";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { MAX_COMMENTS, MAX_COMMENT_TEXT, visibleComments, type DeckComment } from "@/lib/slide-comments";
import { seatForUser } from "@/lib/seats";
import { timeAgo } from "@/lib/utils";

export interface CommentsPanelProps {
  comments: DeckComment[]; slideIds: string[]; currentSlideId: string;
  target: { slideId: string; elementId?: string; label: string }; canWrite: boolean;
  onAdd(text: string): void; onReply(id: string, text: string): void; onResolve(id: string, resolved: boolean): void;
  onDelete(id: string): void; onDeleteReply(id: string, replyId: string): void; onJump(slideId: string, elementId?: string): void;
}

export function CommentsPanel(p: CommentsPanelProps) {
  const [scope, setScope] = useState<"slide" | "all">("slide");
  const [showResolved, setShowResolved] = useState(false);
  const [draft, setDraft] = useState("");
  const [replying, setReplying] = useState<string | null>(null);
  const [replyDraft, setReplyDraft] = useState("");
  const visible = visibleComments(p.comments, p.slideIds);
  const atCap = visible.length >= MAX_COMMENTS;
  const shown = visible.filter((c) => (showResolved || !c.resolved) && (scope === "all" || c.slideId === p.currentSlideId));

  return (
    <section aria-label="Comments" className="space-y-3">
      <div className="flex gap-1">
        {(["slide", "all"] as const).map((s) => (
          <Button key={s} type="button" size="sm" variant={scope === s ? "secondary" : "ghost"} aria-pressed={scope === s} onClick={() => setScope(s)}>{s === "slide" ? "This slide" : "All slides"}</Button>
        ))}
      </div>
      <label className="flex items-center gap-2 text-xs text-ink-2"><input type="checkbox" checked={showResolved} onChange={(e) => setShowResolved(e.target.checked)} />Show resolved</label>
      {shown.length === 0 && <p className="text-sm text-ink-3">{scope === "slide" ? "No comments on this slide." : "No comments yet."}</p>}
      <ul className="space-y-3">
        {shown.map((c) => {
          const n = p.slideIds.indexOf(c.slideId) + 1;
          return (
            <li key={c.id} data-comment={c.id} className={`rounded-lg border border-border bg-panel p-3 ${c.resolved ? "opacity-60" : ""}`}>
              <div className="flex items-center gap-2"><SeatAvatar name={c.author} seat={seatForUser(c.authorId)} size={20} /><span className="text-sm font-medium text-ink">{c.author}</span><span className="ml-auto text-xs text-ink-3">{c.at ? timeAgo(c.at) : ""}</span></div>
              {scope === "all" && <p className="mt-1 text-xs text-ink-3">Slide {n}</p>}
              <p className="mt-2 whitespace-pre-wrap break-words text-sm text-ink-2">{c.text}</p>
              <ul className="mt-2 space-y-2 border-l border-border pl-2">
                {c.replies.map((r) => (
                  <li key={r.id} className="text-sm">
                    <span className="font-medium text-ink">{r.author}</span>
                    <p className="whitespace-pre-wrap break-words text-ink-2">{r.text}</p>
                    {p.canWrite && <Button type="button" variant="ghost" size="sm" onClick={() => p.onDeleteReply(c.id, r.id)}>Delete reply</Button>}
                  </li>
                ))}
              </ul>
              <div className="mt-2 flex flex-wrap gap-1">
                <Button type="button" variant="ghost" size="sm" onClick={() => p.onJump(c.slideId, c.elementId)}>Go to slide {n}</Button>
                {p.canWrite && <>
                  <Button type="button" variant="ghost" size="sm" onClick={() => { setReplying(replying === c.id ? null : c.id); setReplyDraft(""); }}>Reply</Button>
                  <Button type="button" variant="ghost" size="sm" onClick={() => p.onResolve(c.id, !c.resolved)}>{c.resolved ? "Reopen" : "Resolve"}</Button>
                  <Button type="button" variant="ghost" size="sm" onClick={() => p.onDelete(c.id)}>Delete</Button>
                </>}
              </div>
              {p.canWrite && replying === c.id && (
                <div className="mt-2 space-y-1">
                  <Textarea autoFocus value={replyDraft} maxLength={MAX_COMMENT_TEXT} onChange={(e) => setReplyDraft(e.target.value)} aria-label="Reply" rows={2} />
                  <Button type="button" size="sm" disabled={!replyDraft.trim()} onClick={() => { p.onReply(c.id, replyDraft.trim()); setReplying(null); setReplyDraft(""); }}>Send reply</Button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {p.canWrite && (
        <div className="space-y-1">
          <Textarea value={draft} maxLength={MAX_COMMENT_TEXT} onChange={(e) => setDraft(e.target.value)} placeholder="Add a comment" aria-label="Add a comment" rows={3} disabled={atCap} />
          {atCap && <p className="text-xs text-ink-3">This deck has the most comments it can hold.</p>}
          <Button type="button" size="sm" disabled={atCap || !draft.trim()} onClick={() => { p.onAdd(draft.trim()); setDraft(""); }}>Comment on {p.target.label}</Button>
        </div>
      )}
    </section>
  );
}
