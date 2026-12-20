"use client";

import { toast } from "sonner";
import { exportPptx } from "@/lib/pptx";
import { Palette, RotateCw, Bold, Download, Image as ImageIcon, Circle, Copy, Italic, Minus, Play, Plus, Redo2, Square, Trash2, Type, Undo2, AlignCenter, AlignLeft, AlignRight, BringToFront, SendToBack } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useMe } from "@/api/auth";
import { downloadUrl, useUpload, type FileEntry } from "@/api/workspaces";
import { ErrorState } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { usePageMeta } from "@/hooks/use-page-meta";
import { usePeers } from "@/lib/collab/awareness";
import { useCollab, type CollabSession } from "@/lib/collab/session";
import { downloadBlob, withExtension } from "@/lib/download";
import { takePendingImport } from "@/lib/pendingImport";
import { seatForUser } from "@/lib/seats";
import {
  addElement, addSlide, clampRect, createDeckHistory, deleteElements, deleteSlide, duplicateSlide, ensureDeck, loadDeck, moveSlide, slideIds, readDeck, restack,
  normaliseRotation, readTheme, setDeckTheme, setElementText, setNotes, setSlideBg, SLIDE_H, SLIDE_W, TEXT_PLACEHOLDER, updateElements, type ElementPatch, type ElementType, type SlideElement,
} from "@/lib/slides";

// Bigger grab handles on touch screens.
const HANDLE = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches ? 28 : 14;
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
import { cn } from "@/lib/utils";
import { Present } from "./present";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { LAYOUTS } from "@/lib/slide-layouts";
import { FONT_CHOICES, getTheme, resolveColor, THEME_TOKENS, THEMES, type SlideTheme } from "@/lib/slide-themes";
import { slideFontsClass } from "./fonts";
import { ElementView, SlideView, textStyle } from "./slide-view";

type Handle = "nw" | "ne" | "sw" | "se";
type Gesture = { kind: "move" | "rotate" | Handle; id: string; startX: number; startY: number; orig: SlideElement };

function Surface({ session, file, synced, status, workspaceId }: { session: CollabSession; file: FileEntry; synced: boolean; status: string; workspaceId: string }) {
  const upload = useUpload(workspaceId);
  const imageInput = useRef<HTMLInputElement>(null);
  const me = useMe().data!;
  const peers = usePeers(session.provider);
  const doc = session.doc;
  const readOnly = session.readOnly;
  // No destroy(): React's dev double-mount would leave a destroyed manager that tracks nothing. It listens only to this doc, which is destroyed with the session.
  const history = useMemo(() => createDeckHistory(doc), [doc]);

  // Re-render on any change to the deck or to the undo stacks.
  const store = useMemo(() => {
    let version = 0;
    return {
      subscribe(cb: () => void) {
        const bump = () => { version++; cb(); };
        // meta too: it holds the theme, which anyone in the deck may switch
        const order = doc.getArray("order"), slides = doc.getMap("slides"), meta = doc.getMap("meta");
        order.observe(bump); slides.observeDeep(bump); meta.observe(bump);
        history.on("stack-item-added", bump); history.on("stack-item-popped", bump); history.on("stack-cleared", bump);
        return () => { order.unobserve(bump); slides.unobserveDeep(bump); meta.unobserve(bump); history.off("stack-item-added", bump); history.off("stack-item-popped", bump); history.off("stack-cleared", bump); };
      },
      get: () => version,
    };
  }, [doc, history]);
  const version = useSyncExternalStore(store.subscribe, store.get, () => 0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const deck = useMemo(() => readDeck(doc), [doc, version]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const theme = useMemo(() => getTheme(readTheme(doc)), [doc, version]);

  // A brand-new deck gets its first slide from whoever opens it first, once the stored state has arrived.
  useEffect(() => {
    if (!synced || readOnly) return;
    const pending = slideIds(doc).length === 0 ? takePendingImport(file.id, "slides") : null;
    if (pending) loadDeck(doc, pending.deck); else ensureDeck(doc);
  }, [synced, readOnly, doc, file.id]);

  const [rawIndex, setIndex] = useState(0);
  const index = Math.max(0, Math.min(rawIndex, deck.length - 1));
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [presenting, setPresenting] = useState(false);
  const [gesture, setGesture] = useState<{ g: Gesture; rect: { x: number; y: number; w: number; h: number }; rot: number } | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [stageBox, setStageBox] = useState<HTMLDivElement | null>(null); // state, not a ref: the box only exists once the first slide does
  const [stageW, setStageW] = useState(800);
  const slide = deck[index];
  const sel = slide?.elements.find((e) => e.id === selected) ?? null;

  useEffect(() => {
    const el = stageBox; if (!el) return;
    // Stacked (narrow) layout: the stage is as tall as it needs to be, so only the width limits it. Side by side: fit the box.
    const ro = new ResizeObserver(() => {
      const fitWidth = el.clientWidth - 32;
      setStageW(Math.max(160, window.matchMedia("(min-width: 768px)").matches ? Math.min(fitWidth, (el.clientHeight - 32) * (SLIDE_W / SLIDE_H)) : fitWidth));
    });
    ro.observe(el); return () => ro.disconnect();
  }, [stageBox]);
  usePageMeta({ title: file.name, kind: "slides", peers: [{ id: me.id, name: me.display_name, seat: seatForUser(me.id) }, ...peers] });

  const scale = stageW / SLIDE_W;
  // Save the edit box's text whenever it goes away, however that happens (a click on the stage, another
  // slide, Present, a new box). React does not fire blur on an element it removes, so blur alone lost text.
  const slideId = slide?.id;
  const editRef = useCallback((el: HTMLTextAreaElement | null) => {
    if (!el || !slideId || !editing || readOnly) return;
    return () => setElementText(doc, slideId, editing, el.value);
  }, [doc, slideId, editing, readOnly]);
  const patch = useCallback((p: ElementPatch) => { if (slide && selected && !readOnly) updateElements(doc, slide.id, [selected], p); }, [doc, slide, selected, readOnly]);

  const add = (type: ElementType) => {
    if (!slide || readOnly) return;
    const id = addElement(doc, slide.id, type);
    if (id) { setSelected(id); if (type === "text") setEditing(id); }
  };

  const imageUrl = useCallback((blobId: string) => downloadUrl(blobId, 1), []);
  const addImage = async (picked: File) => {
    if (!slide || readOnly) return;
    if (!IMAGE_TYPES.includes(picked.type)) { toast.error("Use a PNG, JPEG, GIF or WebP image."); return; }
    if (picked.size > MAX_IMAGE_BYTES) { toast.error("That image is larger than 5 MB."); return; }
    try {
      const bitmap = await createImageBitmap(picked);
      const w = Math.min(640, bitmap.width), h = Math.round(w * (bitmap.height / bitmap.width));
      bitmap.close();
      const stored = await upload.mutateAsync({ file: picked, folderId: null });
      const id = addElement(doc, slide.id, "image", { blobId: stored.id, w, h: Math.min(h, SLIDE_H), x: Math.round((SLIDE_W - w) / 2), y: Math.max(0, Math.round((SLIDE_H - h) / 2)) });
      if (id) setSelected(id);
    } catch (err) { toast.error(err instanceof Error ? err.message : "Could not add that image."); }
  };

  // Drag and resize happen on a local copy; one write on release keeps it a single undo step.
  const begin = (e: React.PointerEvent, el: SlideElement, kind: Gesture["kind"]) => {
    if (readOnly || editing) return;
    e.stopPropagation(); e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setSelected(el.id);
    setGesture({ g: { kind, id: el.id, startX: e.clientX, startY: e.clientY, orig: el }, rect: { x: el.x, y: el.y, w: el.w, h: el.h }, rot: el.rot });
  };
  const moveGesture = (e: React.PointerEvent) => {
    if (!gesture) return;
    const { g } = gesture; const dx = (e.clientX - g.startX) / scale, dy = (e.clientY - g.startY) / scale; const o = g.orig;
    if (g.kind === "rotate") {
      // angle of the pointer about the element's centre, in slide coordinates; 0° = handle straight up
      const box = stageRef.current?.getBoundingClientRect(); if (!box) return;
      const px = (e.clientX - box.left) / scale, py = (e.clientY - box.top) / scale;
      let deg = (Math.atan2(py - (o.y + o.h / 2), px - (o.x + o.w / 2)) * 180) / Math.PI + 90;
      if (e.shiftKey) deg = Math.round(deg / 15) * 15;
      setGesture({ ...gesture, rot: normaliseRotation(Math.round(deg * 10) / 10) });
      return;
    }
    let r = { x: o.x, y: o.y, w: o.w, h: o.h };
    if (g.kind === "move") r = { ...r, x: o.x + dx, y: o.y + dy };
    else {
      if (g.kind.includes("e")) r.w = o.w + dx;
      if (g.kind.includes("w")) { r.x = o.x + dx; r.w = o.w - dx; }
      if (g.kind.includes("s")) r.h = o.h + dy;
      if (g.kind.includes("n")) { r.y = o.y + dy; r.h = o.h - dy; }
    }
    setGesture({ g, rect: clampRect({ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) }), rot: o.rot });
  };
  const endGesture = () => {
    if (gesture && slide) updateElements(doc, slide.id, [gesture.g.id], gesture.g.kind === "rotate" ? { rot: gesture.rot } : gesture.rect);
    setGesture(null);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if ((e.target as HTMLElement).closest("input, textarea, [contenteditable]")) return;
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (!readOnly) { if (e.shiftKey) history.redo(); else history.undo(); } return; }
    if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); if (!readOnly) history.redo(); return; }
    if (readOnly || !slide) return;
    if (sel && (e.key === "Delete" || e.key === "Backspace")) { e.preventDefault(); deleteElements(doc, slide.id, [sel.id]); setSelected(null); }
    else if (sel && e.key === "Enter" && sel.type === "text") { e.preventDefault(); setEditing(sel.id); }
    else if (sel && e.key.startsWith("Arrow")) {
      e.preventDefault(); const s = e.shiftKey ? 10 : 1;
      patch({ x: sel.x + (e.key === "ArrowRight" ? s : e.key === "ArrowLeft" ? -s : 0), y: sel.y + (e.key === "ArrowDown" ? s : e.key === "ArrowUp" ? -s : 0) });
    } else if (!sel && e.key === "ArrowDown") setIndex((i) => Math.min(deck.length - 1, i + 1));
    else if (!sel && e.key === "ArrowUp") setIndex((i) => Math.max(0, i - 1));
  };

  if (!slide) return <div className="p-6 text-sm text-ink-3" aria-busy="true">{synced ? "Preparing the deck…" : "Opening deck…"}</div>;
  const shown = (e: SlideElement) => (gesture?.g.id === e.id ? { ...e, ...gesture.rect, rot: gesture.rot } : e);
  const tool = (label: string, Icon: React.ElementType, onClick: () => void, disabled = false) => (
    <Button type="button" variant="ghost" size="sm" aria-label={label} title={label} disabled={disabled || readOnly} onClick={onClick}><Icon className="size-4" /></Button>
  );

  const inspector = (<>
          {sel ? (
            <>
              <div className="font-medium capitalize">{sel.type}</div>
              {sel.type !== "line" && sel.type !== "image" && <Color label="Fill" theme={theme} value={sel.fill || "#ffffff"} disabled={readOnly} onChange={(v) => patch({ fill: v })} onClear={sel.type === "text" ? () => patch({ fill: "" }) : undefined} />}
              {sel.type !== "image" && <Color label={sel.type === "line" ? "Line colour" : "Outline"} theme={theme} value={sel.stroke || "#0f172a"} disabled={readOnly} onChange={(v) => patch({ stroke: v })} onClear={sel.type === "line" ? undefined : () => patch({ stroke: "" })} />}
              {sel.type === "text" && (
                <>
                  <Color label="Text colour" theme={theme} value={sel.color} disabled={readOnly} onChange={(v) => patch({ color: v })} />
                  <label className="block text-xs text-ink-3">Font
                    <select aria-label="Font" value={sel.font} disabled={readOnly} onChange={(e) => patch({ font: e.target.value })} className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink">
                      <option value="">Automatic ({sel.role === "title" ? "title" : "body"} font)</option>
                      <option value="theme:title">Title font (theme)</option>
                      <option value="theme:body">Body font (theme)</option>
                      {FONT_CHOICES.map((f) => <option key={f} value={f}>{f}</option>)}
                    </select>
                  </label>
                  <label className="block text-xs text-ink-3">Size
                    <input type="number" min={8} max={200} value={sel.fontSize} disabled={readOnly} onChange={(e) => patch({ fontSize: Math.max(8, Math.min(200, Number(e.target.value) || 32)) })} className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink" />
                  </label>
                  <div className="flex gap-1">
                    <Button type="button" size="sm" variant={sel.bold ? "default" : "outline"} aria-label="Bold" aria-pressed={sel.bold} disabled={readOnly} onClick={() => patch({ bold: !sel.bold })}><Bold className="size-4" /></Button>
                    <Button type="button" size="sm" variant={sel.italic ? "default" : "outline"} aria-label="Italic" aria-pressed={sel.italic} disabled={readOnly} onClick={() => patch({ italic: !sel.italic })}><Italic className="size-4" /></Button>
                    {([["left", AlignLeft], ["center", AlignCenter], ["right", AlignRight]] as const).map(([a, I]) => (
                      <Button key={a} type="button" size="sm" variant={sel.align === a ? "default" : "outline"} aria-label={`Align ${a}`} disabled={readOnly} onClick={() => patch({ align: a })}><I className="size-4" /></Button>
                    ))}
                  </div>
                </>
              )}
              <div className="flex gap-2">
                <label className="block w-20 text-xs text-ink-3">Rotation
                  <RotationField key={sel.id} value={sel.rot} disabled={readOnly} onCommit={(rot) => patch({ rot })} />
                </label>
                <label className="block flex-1 text-xs text-ink-3">Opacity {Math.round(sel.opacity * 100)}%
                  <input type="range" aria-label="Opacity" min={0} max={100} value={Math.round(sel.opacity * 100)} disabled={readOnly} onChange={(e) => patch({ opacity: Math.min(1, Math.max(0, Number(e.target.value) / 100)) })} className="mt-2 w-full" />
                </label>
              </div>
              {!readOnly && (
                <div className="flex gap-1">
                  <Button type="button" size="sm" variant="outline" aria-label="Bring to front" onClick={() => restack(doc, slide.id, sel.id, "front")}><BringToFront className="size-4" /></Button>
                  <Button type="button" size="sm" variant="outline" aria-label="Send to back" onClick={() => restack(doc, slide.id, sel.id, "back")}><SendToBack className="size-4" /></Button>
                  <Button type="button" size="sm" variant="outline" aria-label="Delete element" onClick={() => { deleteElements(doc, slide.id, [sel.id]); setSelected(null); }}><Trash2 className="size-4" /></Button>
                </div>
              )}
            </>
          ) : (
            <Color label="Slide background" theme={theme} value={slide.bg} disabled={readOnly} onChange={(v) => setSlideBg(doc, slide.id, v)} />
          )}
        </>);

  return (
    <div className={cn("flex h-full min-h-0 flex-col", slideFontsClass)} onKeyDown={onKey} tabIndex={-1}>
      <div className="flex flex-wrap items-center gap-1 border-b border-border px-3 py-1.5" role="toolbar" aria-label="Slide tools">
        {tool("Undo", Undo2, () => history.undo(), history.undoStack.length === 0)}
        {tool("Redo", Redo2, () => history.redo(), history.redoStack.length === 0)}
        <span className="mx-1 h-5 w-px bg-border" aria-hidden />
        {tool("Add text box", Type, () => add("text"))}
        {tool("Add rectangle", Square, () => add("rect"))}
        {tool("Add ellipse", Circle, () => add("ellipse"))}
        {tool("Add line", Minus, () => add("line"))}
        {<Button type="button" variant="ghost" size="sm" aria-label="Add image" title="Add image" disabled={readOnly || upload.isPending} onClick={() => imageInput.current?.click()}><ImageIcon className="size-4" /></Button>}
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button type="button" variant="ghost" size="sm" aria-label="Theme" title="Theme" disabled={readOnly}><Palette className="size-4" /></Button></DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="min-w-48">
            <DropdownMenuRadioGroup value={theme.id} onValueChange={(v) => setDeckTheme(doc, v)}>
              {THEMES.map((t) => (
                <DropdownMenuRadioItem key={t.id} value={t.id}>
                  <span className="flex gap-0.5" aria-hidden>{(["bg", "text", "accent1", "accent2", "accent3", "accent4"] as const).map((k) => <span key={k} className="size-3 rounded-sm border border-border" style={{ background: t.colors[k] }} />)}</span>
                  {t.name}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
        <input ref={imageInput} type="file" hidden accept={IMAGE_TYPES.join(",")} aria-label="Choose an image" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void addImage(f); }} />
        <Button type="button" variant="ghost" size="sm" aria-label="Export as PowerPoint" title="Export as .pptx" onClick={() => void exportPptx(deck, file.name, fetchImageData, theme.id).then((b) => downloadBlob(b, withExtension(file.name, ".pptx"))).catch(() => toast.error("Could not export this deck."))}><Download className="size-4" /></Button>
        <span className="ml-auto text-xs text-ink-3" role="status">{readOnly ? "View only" : status === "connected" ? "Saved live" : status}</span>
        <Button type="button" size="sm" onClick={() => setPresenting(true)}><Play className="size-4" /> Present</Button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <nav aria-label="Slides" className="shrink-0 overflow-x-auto border-b border-border p-2 md:w-48 md:overflow-y-auto md:overflow-x-hidden md:border-b-0 md:border-r">
          <ol className="flex gap-2 md:block md:space-y-2">
            {deck.map((s, i) => (
              <li key={s.id} className="shrink-0 md:shrink" draggable={!readOnly} onDragStart={() => setDragFrom(i)} onDragOver={(e) => { if (dragFrom !== null) e.preventDefault(); }}
                onDrop={() => { if (dragFrom !== null) moveSlide(doc, dragFrom, i); setDragFrom(null); setIndex(i); }}>
                <button type="button" onClick={() => setIndex(i)} aria-label={`Slide ${i + 1}`} aria-current={i === index}
                  className={cn("flex w-full items-start gap-1.5 rounded-md p-1 text-left", i === index ? "bg-raised ring-2 ring-ring/60" : "hover:bg-raised/60")}>
                  <span className="w-4 shrink-0 pt-1 text-right text-[11px] text-ink-3">{i + 1}</span>
                  <span className="pointer-events-none block overflow-hidden rounded border border-border"><SlideView slide={s} theme={theme} scale={0.11} imageUrl={imageUrl} /></span>
                </button>
              </li>
            ))}
          </ol>
          {!readOnly && (
            <div className="mt-2 flex gap-1 md:mt-3">
              <DropdownMenu>
                <DropdownMenuTrigger asChild><Button type="button" variant="outline" size="sm" aria-label="New slide" title="New slide"><Plus className="size-4" /></Button></DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  {LAYOUTS.map((l) => <DropdownMenuItem key={l.id} onSelect={() => { if (addSlide(doc, index, l.id)) { setIndex(index + 1); setSelected(null); } }}>{l.name}</DropdownMenuItem>)}
                </DropdownMenuContent>
              </DropdownMenu>
              <Button type="button" variant="outline" size="sm" aria-label="Duplicate slide" onClick={() => { if (duplicateSlide(doc, slide.id)) setIndex(index + 1); }}><Copy className="size-4" /></Button>
              <Button type="button" variant="outline" size="sm" aria-label="Delete slide" disabled={deck.length <= 1} onClick={() => deleteSlide(doc, slide.id)}><Trash2 className="size-4" /></Button>
            </div>
          )}
        </nav>

        <div className="flex min-w-0 flex-1 flex-col">
          <div ref={setStageBox} className="flex min-h-0 flex-1 items-center justify-center overflow-auto bg-raised/50 p-4" onPointerDown={() => { setSelected(null); setEditing(null); }}>
            <div ref={stageRef} className="shadow-lg ring-1 ring-border" style={{ width: SLIDE_W * scale, height: SLIDE_H * scale }} data-testid="stage" onPointerMove={moveGesture} onPointerUp={endGesture} onPointerCancel={() => setGesture(null)}>
              <SlideView slide={{ ...slide, elements: [] }} theme={theme} scale={scale} imageUrl={imageUrl}>
                {slide.elements.map((raw) => {
                  const e = shown(raw); const isSel = e.id === selected; const isEditing = e.id === editing;
                  return (
                    <div key={e.id}>
                      {isEditing ? (
                        <textarea ref={editRef} autoFocus aria-label="Edit text" defaultValue={e.text}
                          // Typing replaces the placeholder; real text keeps the caret at its end (focus alone puts it at the start).
                          onFocus={(ev) => { const t = ev.currentTarget; if (t.value === TEXT_PLACEHOLDER) t.select(); else t.setSelectionRange(t.value.length, t.value.length); }}
                          onBlur={(ev) => { setElementText(doc, slide.id, e.id, ev.target.value); setEditing(null); }}
                          onKeyDown={(ev) => { if (ev.key === "Escape") (ev.target as HTMLTextAreaElement).blur(); }}
                          onPointerDown={(ev) => ev.stopPropagation()}
                          style={{ position: "absolute", left: e.x, top: e.y, width: e.w, height: Math.max(e.h, 40), ...textStyle(e, theme), background: "rgba(255,255,255,0.85)", outline: "2px solid #3b82f6", resize: "none" }} />
                      ) : (
                        <div onPointerDown={(ev) => begin(ev, raw, "move")} onDoubleClick={() => { if (!readOnly && e.type === "text") setEditing(e.id); }} style={{ cursor: readOnly ? "default" : "move", touchAction: "none" }}>
                          <ElementView e={e} theme={theme} imageUrl={imageUrl} prompts={!readOnly} />
                          {/* A wider hit area so thin lines can be picked up. */}
                          <div style={{ position: "absolute", left: e.x, top: e.y - (e.type === "line" ? 10 : 0), width: e.w, height: e.type === "line" ? 20 : e.h }} data-element={e.id} />
                        </div>
                      )}
                      {isSel && !isEditing && !readOnly && (
                        <>
                          <div style={{ position: "absolute", left: e.x, top: e.y, width: e.w, height: e.h, outline: "2px solid #3b82f6", pointerEvents: "none", transform: e.rot ? `rotate(${e.rot}deg)` : undefined }} />
                          <div role="presentation" data-handle="rotate" title="Rotate (Shift: 15° steps)" onPointerDown={(ev) => begin(ev, raw, "rotate")}
                            style={{ position: "absolute", touchAction: "none", left: e.x + e.w / 2 - HANDLE / 2 / scale, top: e.y - (HANDLE * 2.5) / scale, width: HANDLE / scale, height: HANDLE / scale, borderRadius: "50%", background: "#3b82f6", border: `${2 / scale}px solid #fff`, cursor: "grab", display: "grid", placeItems: "center" }}>
                            <RotateCw style={{ width: (HANDLE * 0.7) / scale, height: (HANDLE * 0.7) / scale, color: "#fff" }} aria-hidden />
                          </div>
                          {(["nw", "ne", "sw", "se"] as Handle[]).map((h) => (
                            <div key={h} role="presentation" data-handle={h} onPointerDown={(ev) => begin(ev, raw, h)}
                              style={{ position: "absolute", touchAction: "none", width: HANDLE / scale, height: HANDLE / scale, background: "#fff", border: `${2 / scale}px solid #3b82f6`, left: (h.includes("w") ? e.x : e.x + e.w) - HANDLE / 2 / scale, top: (h.includes("n") ? e.y : e.y + e.h) - HANDLE / 2 / scale, cursor: `${h}-resize` }} />
                          ))}
                        </>
                      )}
                    </div>
                  );
                })}
              </SlideView>
            </div>
          </div>

          <div className="border-t border-border p-2">
            <label className="sr-only" htmlFor="notes">Speaker notes</label>
            <textarea id="notes" key={slide.id} rows={2} readOnly={readOnly} placeholder="Speaker notes" defaultValue={slide.notes}
              onBlur={(e) => setNotes(doc, slide.id, e.target.value)}
              className="w-full resize-none rounded-md border border-border bg-panel px-2 py-1 text-sm" />
          </div>
          <details className="border-t border-border p-2 text-sm lg:hidden">
            <summary className="cursor-pointer py-1 text-xs font-medium text-ink-2">{sel ? `Edit ${sel.type}` : "Slide background"}</summary>
            <div className="space-y-3 pt-2">{inspector}</div>
          </details>
        </div>

        <aside aria-label="Properties" className="hidden w-56 shrink-0 space-y-3 overflow-y-auto border-l border-border p-3 text-sm lg:block">{inspector}</aside>
      </div>
      {presenting && <Present slides={deck} theme={theme} start={index} onExit={() => setPresenting(false)} imageUrl={imageUrl} />}
    </div>
  );
}

/** A stored slide image as a data URL, for embedding in an exported .pptx. */
async function fetchImageData(blobId: string): Promise<string | null> {
  try {
    const res = await fetch(downloadUrl(blobId, 1), { credentials: "same-origin" });
    if (!res.ok) return null;
    const bytes = new Uint8Array(await res.arrayBuffer());
    const kind = bytes[0] === 0x89 ? "png" : bytes[0] === 0xff ? "jpeg" : bytes[0] === 0x47 ? "gif" : bytes[0] === 0x52 ? "webp" : null;
    if (!kind) return null;
    let bin = ""; for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return `data:image/${kind};base64,${btoa(bin)}`;
  } catch { return null; }
}

/** Degrees, typed freely ("-", "-3", …) and written once on Enter or blur; Escape or a non-number restores. */
function RotationField({ value, disabled, onCommit }: { value: number; disabled?: boolean; onCommit: (rot: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft !== null && draft.trim() !== "" && Number.isFinite(Number(draft))) {
      const rot = normaliseRotation(Number(draft));
      if (rot !== value) onCommit(rot);
    }
    setDraft(null);
  };
  return (
    <input type="text" inputMode="numeric" aria-label="Rotation" value={draft ?? String(Math.round(value * 10) / 10)} disabled={disabled}
      onChange={(e) => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } else if (e.key === "Escape") { e.stopPropagation(); setDraft(null); } }}
      className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink" />
  );
}

function Color({ label, value, theme, onChange, onClear, disabled }: { label: string; value: string; theme: SlideTheme; onChange: (v: string) => void; onClear?: () => void; disabled?: boolean }) {
  // The picker shows (and edits) the resolved colour; a pick is a literal. The swatches set theme references.
  const shown = resolveColor(value, theme);
  return (
    <div className="block text-xs text-ink-3">
      <span>{label}</span>
      <span className="mt-1 flex items-center gap-2">
        <input type="color" aria-label={label} value={/^#[0-9a-f]{6}$/i.test(shown) ? shown : "#ffffff"} disabled={disabled} onChange={(e) => onChange(e.target.value)} className="h-8 w-10 rounded border border-border bg-panel" />
        {onClear && !disabled && <button type="button" className="text-xs underline" onClick={onClear}>None</button>}
      </span>
      {!disabled && (
        <span className="mt-1.5 flex flex-wrap gap-1">
          {THEME_TOKENS.map((t) => (
            <button key={t} type="button" aria-label={`${label} theme colour ${t}`} aria-pressed={value === `theme:${t}`} title={`Theme: ${t}`} onClick={() => onChange(`theme:${t}`)}
              className={cn("size-5 rounded border border-border", value === `theme:${t}` && "ring-2 ring-ring")} style={{ background: theme.colors[t] }} />
          ))}
        </span>
      )}
    </div>
  );
}

export default function SlidesEditor({ file, workspaceId }: { file: FileEntry; workspaceId: string }) {
  const collab = useCollab(file.id);
  usePageMeta(collab.session ? undefined : { title: file.name, kind: "slides", peers: [] });
  if (collab.error) return <ErrorState title="This deck didn't open" error={new Error(collab.error)} onRetry={() => location.reload()} />;
  if (!collab.session) return <div className="animate-pulse p-4" aria-busy="true" aria-label="Opening deck"><div className="h-8 rounded bg-raised" /><div className="mt-3 h-80 rounded bg-raised/60" /></div>;
  return <Surface key={collab.session.fileId} session={collab.session} file={file} synced={collab.synced} status={collab.status} workspaceId={workspaceId} />;
}
