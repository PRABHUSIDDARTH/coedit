"use client";

import { toast } from "sonner";
import { CommentsPanel } from "./comments-panel";
import { useComments } from "./use-comments";
import { addComment, addReply, deleteComment, deleteReply, openCounts, readComments, setResolved, visibleComments } from "@/lib/slide-comments";
import { exportPptx } from "@/lib/pptx";
import { ArrowDown, ArrowUp, ChevronDown, Table as TableIcon, Group, Shapes, Palette, RotateCw, Ungroup, Bold, Download, Image as ImageIcon, Circle, Copy, Italic, Minus, Play, Plus, Redo2, Square, Trash2, Type, Undo2, AlignCenter, AlignLeft, AlignRight, BringToFront, SendToBack, MessageSquare, BarChart3 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMe } from "@/api/auth";
import type { ChartSource } from "@/lib/chart";
import { readSheetRange, SnapshotError } from "@/lib/sheet-snapshot";
import { downloadUrl, useTree, useUpload, type FileEntry } from "@/api/workspaces";
import { ErrorState } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { ChartInspector } from "./chart-inspector";
import { usePageMeta } from "@/hooks/use-page-meta";
import { usePeers } from "@/lib/collab/awareness";
import { useCollab, type CollabSession } from "@/lib/collab/session";
import { downloadBlob, withExtension } from "@/lib/download";
import { takePendingImport } from "@/lib/pendingImport";
import { seatForUser } from "@/lib/seats";
import { alignRects, boundsOf, distributeRects, expandGroups, scaleRects, snapRect, type Guide, type Rect } from "@/lib/slide-arrange";
import { CLIPBOARD_MIME, parseClipboard, pasteElements, serializeElements, type ClipboardPayload } from "@/lib/slide-clipboard";
import {
  readSlide, addChart, setChart, setChartData, addElement, editDeck, setCrop, addTable, insertTableCol, insertTableRow, removeTableCol, removeTableRow, setCellText, setTableHeader, ensureRich, mirrorRichText, richFragment, addSlide, clampRect, createDeckHistory, deleteElements, deleteSlide, duplicateSlide, ensureDeck, groupElements, loadDeck, MAX_ELEMENTS, moveElements, moveSlide, slideIds, restack,
  moveAnim, setAnim, setTransition, setElementRects, ungroupElements, normaliseRotation, setDeckTheme, setNotes, setSlideBg, SLIDE_H, SLIDE_W, updateElements, type ElementPatch, type ElementType, type SlideElement,
} from "@/lib/slides";

// Bigger grab handles on touch screens.
const HANDLE = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)").matches ? 28 : 14;
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
import { cn } from "@/lib/utils";
import { animSteps, ANIM_KINDS, leftOutOfPptx, MOTION_MS, TRANSITION_KINDS, type AnimKind, type TransitionKind } from "@/lib/slide-motion";
import { Present } from "./present";
import { PresenterSession } from "./presenter-view";
import { useDeck } from "./use-deck";
import type { Editor as TipTapEditor } from "@tiptap/core";
import { FormatBar } from "./format-bar";
import { RichEditor } from "./rich-editor";
import { TableEditor } from "./table-editor";
import { cropEdge, resetCrop, type CropBox, type CropEdge } from "@/lib/slide-crop";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { LAYOUTS } from "@/lib/slide-layouts";
import { SHAPES } from "@/lib/slide-shapes";
import { FONT_CHOICES, resolveColor, themeVars, THEME_TOKENS, THEMES, type SlideTheme } from "@/lib/slide-themes";
import { slideFontsClass } from "./fonts";
import { ElementView, SlideView, textStyle } from "./slide-view";
import { ArrangeMenu } from "./arrange-menu";
import { PeerSelections } from "./peer-selections";
import { elementsInRect, useSelection } from "./use-selection";

type Handle = "nw" | "ne" | "sw" | "se";
/** A drag on the whole selection: `origs` are the elements as they were at pointer-down, `bounds` their union. */
type Gesture = { kind: "move" | "rotate" | Handle; ids: string[]; startX: number; startY: number; origs: SlideElement[]; bounds: Rect };
const NO_ELEMENTS: SlideElement[] = [];
/** Keep receiving the pointer outside the element; a pointer that is already gone (touch cancel, synthetic events) just throws, so ignore that. */
function capture(el: Element, pointerId: number) { try { el.setPointerCapture?.(pointerId); } catch { /* no active pointer */ } }

function Surface({ session, file, synced, status, workspaceId }: { session: CollabSession; file: FileEntry; synced: boolean; status: string; workspaceId: string }) {
  const upload = useUpload(workspaceId);
  const tree = useTree(workspaceId);
  const [updating, setUpdating] = useState(false);
  const updateBusy = useRef(false);
  const imageInput = useRef<HTMLInputElement>(null);
  const me = useMe().data!;
  const peers = usePeers(session.provider);
  const doc = session.doc;
  const readOnly = session.readOnly;
  // No destroy(): React's dev double-mount would leave a destroyed manager that tracks nothing. It listens only to this doc, which is destroyed with the session.
  const history = useMemo(() => createDeckHistory(doc), [doc]);

  // Re-render on any change to the deck or to the undo stacks.
  const { deck, theme } = useDeck(doc, history);

  // A brand-new deck gets its first slide from whoever opens it first, once the stored state has arrived.
  useEffect(() => {
    if (!synced || readOnly) return;
    const pending = slideIds(doc).length === 0 ? takePendingImport(file.id, "slides") : null;
    if (pending) loadDeck(doc, pending.deck); else ensureDeck(doc);
  }, [synced, readOnly, doc, file.id]);

  const [rawIndex, setIndex] = useState(0);
  const index = Math.max(0, Math.min(rawIndex, deck.length - 1));
  const [editingId, setEditing] = useState<string | null>(null);
  const [richEd, setRichEd] = useState<TipTapEditor | null>(null);
  const [cropFor, setCropFor] = useState<string | null>(null); // the image in crop mode
  const [cropDrag, setCropDrag] = useState<{ id: string; edge: CropEdge; startX: number; startY: number; orig: CropBox; live: CropBox } | null>(null);
  const [cell, setCell] = useState({ r: 0, c: 0 }); // the active table cell, for the inspector and Tab
  const [commentsOpen, setCommentsOpen] = useState(false);
  const pendingSelect = useRef<string | null>(null);
  const comments = useComments(doc);
  const [presentMode, setPresentMode] = useState<{ kind: "single" | "presenter"; start: number } | null>(null);
  const [gesture, setGesture] = useState<{ g: Gesture; rects: Record<string, Rect>; rot: number; guides: Guide[] } | null>(null);
  const [marquee, setMarquee] = useState<{ x0: number; y0: number; x1: number; y1: number; shift: boolean } | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [stageBox, setStageBox] = useState<HTMLDivElement | null>(null); // state, not a ref: the box only exists once the first slide does
  const [stageW, setStageW] = useState(800);
  const slide = deck[index];
  // A peer deleted the box being edited: it is no longer being edited (or drags would stay blocked).
  const editing = editingId !== null && slide?.elements.some((e) => e.id === editingId) ? editingId : null;
  const selection = useSelection(slide?.elements ?? NO_ELEMENTS, slide?.id);
  const selIds = selection.ids;
  const selEls = useMemo(() => (slide ? slide.elements.filter((e) => selIds.includes(e.id)) : NO_ELEMENTS), [slide, selIds]);
  const animated = useMemo(() => (slide ? animSteps(slide.elements).map((id) => slide.elements.find((e) => e.id === id)!) : NO_ELEMENTS), [slide]);
  const sel = selEls[0] ?? null; // the inspector shows the first selected element's values
  const selected = selEls.length === 1 ? selEls[0].id : null;
  // Tell others what is selected (awareness only, never the document); an empty selection clears it.
  const selKey = slide && selIds.length ? `${slide.id}|${selIds.join(",")}` : "";
  const awareness = session.provider?.awareness;
  useEffect(() => {
    if (!awareness) return;
    const [slideId, ids] = selKey.split("|");
    awareness.setLocalStateField("slideSel", selKey ? { slideId, ids: ids.split(",") } : null);
  }, [awareness, selKey]);
  useEffect(() => () => awareness?.setLocalStateField("slideSel", null), [awareness]);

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
  const slideId = slide?.id;
  /** Enter edit mode: a v1 box gets its rich fragment first (one undo step), then the in-box editor opens. */
  const startEditing = useCallback((id: string) => {
    if (readOnly || !slideId) return;
    if (ensureRich(doc, slideId, id)) setEditing(id);
  }, [doc, slideId, readOnly]);
  const startTableEditing = (id: string) => { if (readOnly) return; setCell({ r: 0, c: 0 }); setEditing(id); };
  const addNewTable = () => {
    if (!slide || readOnly) return;
    const id = addTable(doc, slide.id, 3, 3);
    if (id) selection.set([id]);
  };
  const UPDATE_FAILED: Record<string, string> = {
    "no-access": "You can no longer open that sheet, so the chart was not updated.",
    gone: "That sheet was deleted, so the chart was not updated.",
    timeout: "The sheet took too long to open, so the chart was not updated.",
    empty: "That range has no numbers now, so the chart was left as it was.",
    range: "That range is not valid, so the chart was left as it was.",
  };
  /** Refresh a chart's data from its source sheet: one read, one undo step, and the chart untouched on any failure. */
  const updateChart = async (slideId: string, id: string, source: ChartSource) => {
    if (readOnly || updateBusy.current) return;
    updateBusy.current = true; setUpdating(true);
    try {
      const data = await readSheetRange(source);
      setChartData(doc, slideId, id, data, { ...source, at: new Date().toISOString() });
      toast.success("Chart updated from the sheet");
    } catch (e) {
      toast.error(e instanceof SnapshotError ? UPDATE_FAILED[e.reason] : "The chart could not be updated from the sheet.");
    } finally { updateBusy.current = false; setUpdating(false); }
  };
  const patch = useCallback((p: ElementPatch) => { if (slide && selIds.length && !readOnly) updateElements(doc, slide.id, selIds, p); }, [doc, slide, selIds, readOnly]);

  const add = (type: ElementType, init: Partial<SlideElement> = {}) => {
    if (!slide || readOnly) return;
    const id = addElement(doc, slide.id, type, init);
    if (id) { selection.set([id]); if (type === "text") startEditing(id); }
  };

  const imageUrl = useCallback((blobId: string) => downloadUrl(blobId, 1), []);
  // The audience window is a second copy of the app; without one (a blocked popup) it is the same single full screen as before.
  const openPresenter = () => {
    const win = window.open(`/present/${file.id}?from=${index}`, "coedit-audience", "popup,width=1280,height=720");
    if (!win) toast.error("Your browser blocked the second window. Presenting on this screen only.");
    setPresentMode({ kind: win ? "presenter" : "single", start: index });
  };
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
      if (id) selection.set([id]);
    } catch (err) { toast.error(err instanceof Error ? err.message : "Could not add that image."); }
  };

  // Drag and resize happen on a local copy; one write on release keeps it a single undo step.
  const begin = (e: React.PointerEvent, el: SlideElement, kind: Gesture["kind"]) => {
    if (editing || !slide) return;
    e.stopPropagation(); e.preventDefault();
    if (kind === "move" && e.shiftKey) { selection.toggle(el.id); return; }
    let ids = selIds;
    if (kind === "move" && !selIds.includes(el.id)) { ids = expandGroups(slide.elements, [el.id]); selection.set(ids); }
    if (readOnly) return; // viewers can select, not change
    capture(e.currentTarget as HTMLElement, e.pointerId);
    const origs = slide.elements.filter((x) => ids.includes(x.id));
    if (origs.length === 0) return;
    setGesture({
      g: { kind, ids, startX: e.clientX, startY: e.clientY, origs, bounds: boundsOf(origs)! },
      rects: Object.fromEntries(origs.map((o) => [o.id, { x: o.x, y: o.y, w: o.w, h: o.h }])), rot: origs[0].rot, guides: [],
    });
  };
  const toSlide = (e: React.PointerEvent) => {
    const box = stageRef.current?.getBoundingClientRect();
    return { x: (e.clientX - (box?.left ?? 0)) / scale, y: (e.clientY - (box?.top ?? 0)) / scale };
  };
  const beginCrop = (e: React.PointerEvent, el: SlideElement, edge: CropEdge) => {
    if (readOnly) return;
    e.stopPropagation(); e.preventDefault();
    capture(e.currentTarget as HTMLElement, e.pointerId);
    const orig: CropBox = { x: el.x, y: el.y, w: el.w, h: el.h, rot: el.rot, crop: el.crop };
    setCropDrag({ id: el.id, edge, startX: e.clientX, startY: e.clientY, orig, live: orig });
  };
  const moveGesture = (e: React.PointerEvent) => {
    if (cropDrag) {
      // Project the pointer movement onto the picture's own axes, so a rotated image crops along its edges.
      const dx = (e.clientX - cropDrag.startX) / scale, dy = (e.clientY - cropDrag.startY) / scale;
      const a = (cropDrag.orig.rot * Math.PI) / 180, lx = dx * Math.cos(a) + dy * Math.sin(a), ly = -dx * Math.sin(a) + dy * Math.cos(a);
      const d = cropDrag.edge === "l" ? lx : cropDrag.edge === "r" ? -lx : cropDrag.edge === "t" ? ly : -ly;
      setCropDrag({ ...cropDrag, live: cropEdge(cropDrag.orig, cropDrag.edge, d) });
      return;
    }
    if (marquee) { const p = toSlide(e); setMarquee({ ...marquee, x1: p.x, y1: p.y }); return; }
    if (!gesture) return;
    const { g } = gesture; const dx = (e.clientX - g.startX) / scale, dy = (e.clientY - g.startY) / scale; const o = g.origs[0];
    if (g.kind === "rotate") {
      // angle of the pointer about the element's centre, in slide coordinates; 0° = handle straight up
      const p = toSlide(e);
      let deg = (Math.atan2(p.y - (o.y + o.h / 2), p.x - (o.x + o.w / 2)) * 180) / Math.PI + 90;
      if (e.shiftKey) deg = Math.round(deg / 15) * 15;
      setGesture({ ...gesture, rot: normaliseRotation(Math.round(deg * 10) / 10) });
      return;
    }
    const b = g.bounds;
    const r = { ...b };
    let guides: Guide[] = [];
    if (g.kind === "move") {
      r.x = b.x + dx; r.y = b.y + dy;
      if (!e.altKey && slide) { // snap to the slide and to the elements that are not moving; Alt turns it off
        const snap = snapRect(r, slide.elements.filter((x) => !g.ids.includes(x.id)), 6 / scale);
        r.x += snap.dx; r.y += snap.dy; guides = snap.guides;
      }
    } else {
      if (g.kind.includes("e")) r.w = b.w + dx;
      if (g.kind.includes("w")) { r.x = b.x + dx; r.w = b.w - dx; }
      if (g.kind.includes("s")) r.h = b.h + dy;
      if (g.kind.includes("n")) { r.y = b.y + dy; r.h = b.h - dy; }
    }
    const next = clampRect({ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) });
    const scaled = scaleRects(g.origs.map((x) => ({ x: x.x, y: x.y, w: x.w, h: x.h })), b, next);
    setGesture({ g, rects: Object.fromEntries(g.origs.map((x, i) => [x.id, { x: Math.round(scaled[i].x), y: Math.round(scaled[i].y), w: Math.round(scaled[i].w), h: Math.round(scaled[i].h) }])), rot: o.rot, guides });
  };
  const writeCrop = (id: string, box: CropBox) => {
    if (!slide) return;
    // One undo step: the box edge and the crop move together.
    editDeck(doc, () => {
      setElementRects(doc, slide.id, { [id]: { x: Math.round(box.x), y: Math.round(box.y), w: Math.round(box.w), h: Math.round(box.h) } });
      setCrop(doc, slide.id, [id], box.crop);
    });
  };
  const endGesture = () => {
    if (cropDrag) { writeCrop(cropDrag.id, cropDrag.live); setCropDrag(null); return; }
    if (marquee && slide) {
      const r = { x: Math.min(marquee.x0, marquee.x1), y: Math.min(marquee.y0, marquee.y1), w: Math.abs(marquee.x1 - marquee.x0), h: Math.abs(marquee.y1 - marquee.y0) };
      const dragged = r.w * scale > 3 || r.h * scale > 3;
      const hit = dragged ? elementsInRect(slide.elements, r) : [];
      if (dragged || !marquee.shift) selection.set(marquee.shift ? [...selIds, ...hit] : hit);
      setMarquee(null);
      return;
    }
    if (gesture && slide) {
      if (gesture.g.kind === "rotate") updateElements(doc, slide.id, [gesture.g.ids[0]], { rot: gesture.rot });
      else setElementRects(doc, slide.id, gesture.rects); // skips elements a peer deleted meanwhile
    }
    setGesture(null);
  };

  const pasteAndSelect = (payload: ClipboardPayload) => {
    if (!slide || readOnly) return;
    const r = pasteElements(doc, slide.id, payload);
    selection.set(r.ids);
    if (r.dropped > 0) toast.warning(`Pasted ${r.ids.length}, skipped ${r.dropped} (${MAX_ELEMENTS} element limit)`);
  };
  const inField = (t: EventTarget) => !!(t as HTMLElement).closest?.("input, textarea, [contenteditable]");
  const writeClipboard = (e: React.ClipboardEvent) => {
    const { json, text } = serializeElements(selEls);
    e.clipboardData.setData(CLIPBOARD_MIME, json); e.clipboardData.setData("text/plain", text);
    e.preventDefault();
  };
  const onCopy = (e: React.ClipboardEvent) => { if (!inField(e.target) && selEls.length) writeClipboard(e); };
  const onCut = (e: React.ClipboardEvent) => {
    if (inField(e.target) || readOnly || !slide || !selEls.length) return;
    writeClipboard(e); deleteElements(doc, slide.id, selIds); selection.clear();
  };
  const onPaste = (e: React.ClipboardEvent) => {
    if (inField(e.target) || readOnly || !slide) return;
    const raw = e.clipboardData.getData(CLIPBOARD_MIME);
    const payload = raw ? parseClipboard(raw) : null;
    if (payload) { e.preventDefault(); pasteAndSelect(payload); return; }
    const image = [...(e.clipboardData.files ?? [])].find((f) => IMAGE_TYPES.includes(f.type));
    if (image) { e.preventDefault(); void addImage(image); }
  };
  const duplicate = () => {
    const payload = selEls.length ? parseClipboard(serializeElements(selEls).json) : null;
    if (payload) pasteAndSelect(payload);
  };

  const onKey = (e: React.KeyboardEvent) => {
    // Keys typed in a field, a select or a menu (they bubble out of portals) belong to that control, not to the selection.
    const t = e.target as HTMLElement;
    if (e.defaultPrevented || t.closest("input, textarea, select, [contenteditable], [role^=menu]")) return;
    if (t.closest("button") && (e.key === "Enter" || e.key === " ")) return; // activating a focused button
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (!readOnly) { if (e.shiftKey) history.redo(); else history.undo(); } return; }
    if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); if (!readOnly) history.redo(); return; }
    if (!slide) return;
    if (mod && e.key.toLowerCase() === "a") { e.preventDefault(); selection.set(slide.elements.map((x) => x.id)); return; }
    if (e.key === "Escape" && selIds.length) { selection.clear(); return; }
    if (readOnly) return;
    if (mod && e.key.toLowerCase() === "d") { e.preventDefault(); duplicate(); return; }
    if (selIds.length && (e.key === "Delete" || e.key === "Backspace")) { e.preventDefault(); deleteElements(doc, slide.id, selIds); selection.clear(); }
    else if (selected && sel && e.key === "Enter" && sel.type === "text") { e.preventDefault(); startEditing(sel.id); }
    else if (selected && sel && e.key === "Enter" && sel.type === "table") { e.preventDefault(); startTableEditing(sel.id); }
    else if (selIds.length && e.key.startsWith("Arrow")) {
      e.preventDefault(); const s = e.shiftKey ? 10 : 1;
      moveElements(doc, slide.id, selIds, e.key === "ArrowRight" ? s : e.key === "ArrowLeft" ? -s : 0, e.key === "ArrowDown" ? s : e.key === "ArrowUp" ? -s : 0);
    } else if (!selIds.length && e.key === "ArrowDown") setIndex((i) => Math.min(deck.length - 1, i + 1));
    else if (!selIds.length && e.key === "ArrowUp") setIndex((i) => Math.max(0, i - 1));
  };

  // A "Go to" that crosses slides selects its element once that slide is showing (the selection is keyed by slide).
  useEffect(() => {
    const id = pendingSelect.current;
    if (id && slide?.elements.some((e) => e.id === id)) selection.set([id]);
    pendingSelect.current = null;
  }, [slide, selection]);
  if (!slide) return <div className="p-6 text-sm text-ink-3" aria-busy="true">{synced ? "Preparing the deck…" : "Opening deck…"}</div>;
  const shown = (e: SlideElement) => cropDrag?.id === e.id ? { ...e, ...cropDrag.live } : (gesture?.rects[e.id] ? { ...e, ...gesture.rects[e.id], rot: gesture.g.kind === "rotate" ? gesture.rot : e.rot } : e);
  const liveBounds = boundsOf(selEls.map(shown));
  const writeRects = (out: Rect[]) => setElementRects(doc, slide.id, Object.fromEntries(selEls.map((e, i) => [e.id, { x: Math.round(out[i].x), y: Math.round(out[i].y), w: Math.round(out[i].w), h: Math.round(out[i].h) }])));
  const onAlign = (mode: Parameters<typeof alignRects>[1], to: "selection" | "slide") => writeRects(alignRects(selEls.map((e) => ({ x: e.x, y: e.y, w: e.w, h: e.h })), mode, to));
  const onDistribute = (axis: "horizontal" | "vertical") => writeRects(distributeRects(selEls.map((e) => ({ x: e.x, y: e.y, w: e.w, h: e.h })), axis));
  const tool = (label: string, Icon: React.ElementType, onClick: () => void, disabled = false) => (
    <Button type="button" variant="ghost" size="sm" aria-label={label} title={label} disabled={disabled || readOnly} onClick={onClick}><Icon className="size-4" /></Button>
  );

  const canGroup = selEls.length >= 2 && !selEls.every((e) => e.groupId && e.groupId === selEls[0].groupId);
  const canUngroup = selEls.some((e) => e.groupId && slide.elements.filter((x) => x.groupId === e.groupId).length > 1);
  const slideIdList = deck.map((d) => d.id);
  const shownComments = visibleComments(comments, slideIdList);
  const counts = openCounts(comments, slideIdList);
  const openTotal = [...counts.values()].reduce((n, v) => n + v, 0);
  const pick = selEls.length === 1 ? selEls[0] : null;
  const pickLabel = pick ? (pick.type === "text" && pick.text.trim() ? `“${pick.text.trim().slice(0, 24)}”` : pick.type) : `slide ${index + 1}`;
  const who = { id: me.id, name: me.display_name };
  const commentsPane = (
    <CommentsPanel comments={comments} slideIds={slideIdList} currentSlideId={slide.id} canWrite={!readOnly}
      target={{ slideId: slide.id, elementId: pick?.id, label: pickLabel }}
      onAdd={(text) => {
        // Re-checked now: a peer may have deleted the element since the label was drawn.
        const live = readSlide(doc, slide.id)?.elements.some((e) => e.id === pick?.id);
        addComment(doc, who, { slideId: slide.id, elementId: live ? pick?.id : undefined }, text);
      }}
      onReply={(id, text) => addReply(doc, who, id, text)} onResolve={(id, r) => setResolved(doc, id, r)}
      onDelete={(id) => deleteComment(doc, id)} onDeleteReply={(id, rid) => deleteReply(doc, id, rid)}
      onJump={(sid, eid) => { const i = deck.findIndex((d) => d.id === sid); if (i < 0) return; setIndex(i); if (eid) { if (i === index) selection.set([eid]); else pendingSelect.current = eid; } }} />
  );
  const inspector = (<>
          {sel ? (
            <>
              <div className="font-medium capitalize">{selEls.length > 1 ? `${selEls.length} elements` : sel.type}</div>
              {sel.type !== "line" && sel.type !== "image" && sel.type !== "table" && <Color label="Fill" theme={theme} value={sel.fill || "#ffffff"} disabled={readOnly} onChange={(v) => patch({ fill: v })} onClear={sel.type === "text" ? () => patch({ fill: "" }) : undefined} />}
              {sel.type !== "image" && sel.type !== "table" && <Color label={sel.type === "line" ? "Line colour" : "Outline"} theme={theme} value={sel.stroke || "#0f172a"} disabled={readOnly} onChange={(v) => patch({ stroke: v })} onClear={sel.type === "line" ? undefined : () => patch({ stroke: "" })} />}
              {sel.type !== "text" && sel.type !== "image" && sel.type !== "table" && (
                <>
                  <label className="block text-xs text-ink-3">Outline width
                    <input type="number" aria-label="Outline width" min={0} max={40} placeholder="Default" value={sel.strokeWidth || ""} disabled={readOnly}
                      onChange={(e) => { const n = Number(e.target.value); if (e.target.value !== "" && Number.isFinite(n)) patch({ strokeWidth: Math.max(0, Math.min(40, n)) }); }}
                      className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink" />
                  </label>
                  {sel.type === "line" && (
                    <div className="flex gap-1">
                      {([["Dashed", "dash", sel.dash], ["Start arrow", "arrowStart", sel.arrowStart], ["End arrow", "arrowEnd", sel.arrowEnd]] as const).map(([label, key, on]) => (
                        <Button key={key} type="button" size="sm" variant={on ? "default" : "outline"} aria-label={label} aria-pressed={on} disabled={readOnly} onClick={() => patch({ [key]: !on })}>{label}</Button>
                      ))}
                    </div>
                  )}
                </>
              )}
              {sel.type === "image" && selEls.length === 1 && (
                <div className="flex gap-1">
                  <Button type="button" size="sm" variant={cropFor === sel.id ? "default" : "outline"} aria-label="Crop" aria-pressed={cropFor === sel.id} disabled={readOnly} onClick={() => setCropFor(cropFor === sel.id ? null : sel.id)}>Crop</Button>
                  <Button type="button" size="sm" variant="outline" aria-label="Reset crop" disabled={readOnly || !(sel.crop.l || sel.crop.t || sel.crop.r || sel.crop.b)}
                    onClick={() => writeCrop(sel.id, resetCrop({ x: sel.x, y: sel.y, w: sel.w, h: sel.h, rot: sel.rot, crop: sel.crop }))}>Reset crop</Button>
                </div>
              )}
              {sel.type === "chart" && sel.chart && selEls.length === 1 && (
                <ChartInspector chart={sel.chart} source={sel.source} canWrite={!readOnly}
                  sheetName={sel.source ? (tree.data?.files.find((f) => f.id === sel.source!.fileId)?.name ?? null) : null}
                  updating={updating} onUpdate={sel.source ? () => void updateChart(slide.id, sel.id, sel.source!) : undefined}
                  onPatch={(p) => setChart(doc, slide.id, sel.id, p)} onData={(d) => setChartData(doc, slide.id, sel.id, d)} />
              )}
              {sel.type === "table" && sel.table && selEls.length === 1 && (() => {
                const at = { r: Math.min(cell.r, sel.table.rows.length - 1), c: Math.min(cell.c, sel.table.colW.length - 1) };
                const act = (label: string, fn: () => void) => <Button key={label} type="button" size="sm" variant="outline" aria-label={label} disabled={readOnly} onClick={fn}>{label}</Button>;
                return (
                  <>
                    <div className="grid grid-cols-2 gap-1">
                      {act("Insert row above", () => insertTableRow(doc, slide.id, sel.id, at.r))}
                      {act("Insert row below", () => insertTableRow(doc, slide.id, sel.id, at.r + 1))}
                      {act("Delete row", () => removeTableRow(doc, slide.id, sel.id, at.r))}
                      {act("Insert column left", () => insertTableCol(doc, slide.id, sel.id, at.c))}
                      {act("Insert column right", () => insertTableCol(doc, slide.id, sel.id, at.c + 1))}
                      {act("Delete column", () => removeTableCol(doc, slide.id, sel.id, at.c))}
                    </div>
                    <Button type="button" size="sm" variant={sel.table.header ? "default" : "outline"} aria-label="Header row" aria-pressed={sel.table.header} disabled={readOnly} onClick={() => setTableHeader(doc, slide.id, sel.id, !sel.table!.header)}>Header row</Button>
                  </>
                );
              })()}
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
                {selected && (
                  <label className="block w-20 text-xs text-ink-3">Rotation
                    <RotationField key={sel.id} value={sel.rot} disabled={readOnly} onCommit={(rot) => patch({ rot })} />
                  </label>
                )}
                <label className="block flex-1 text-xs text-ink-3">Opacity {Math.round(sel.opacity * 100)}%
                  <input type="range" aria-label="Opacity" min={0} max={100} value={Math.round(sel.opacity * 100)} disabled={readOnly} onChange={(e) => patch({ opacity: Math.min(1, Math.max(0, Number(e.target.value) / 100)) })} className="mt-2 w-full" />
                </label>
              </div>
              <label className="block text-xs text-ink-3">Animation
                <select aria-label="Animation" value={sel.anim?.kind ?? "none"} disabled={readOnly}
                  onChange={(e) => setAnim(doc, slide.id, selIds, e.target.value === "none" ? null : (e.target.value as AnimKind))}
                  className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink">
                  <option value="none">None</option>
                  {ANIM_KINDS.map((k) => <option key={k} value={k}>{ANIM_LABELS[k]}</option>)}
                </select>
              </label>
              {!readOnly && (
                <div className="flex gap-1">
                  <Button type="button" size="sm" variant="outline" aria-label="Bring to front" onClick={() => selIds.forEach((id) => restack(doc, slide.id, id, "front"))}><BringToFront className="size-4" /></Button>
                  <Button type="button" size="sm" variant="outline" aria-label="Send to back" onClick={() => [...selIds].reverse().forEach((id) => restack(doc, slide.id, id, "back"))}><SendToBack className="size-4" /></Button>
                  {canGroup && <Button type="button" size="sm" variant="outline" aria-label="Group" title="Group" onClick={() => { groupElements(doc, slide.id, selIds); }}><Group className="size-4" /></Button>}
                  {canUngroup && <Button type="button" size="sm" variant="outline" aria-label="Ungroup" title="Ungroup" onClick={() => ungroupElements(doc, slide.id, selIds)}><Ungroup className="size-4" /></Button>}
                  <Button type="button" size="sm" variant="outline" aria-label="Delete element" onClick={() => { deleteElements(doc, slide.id, selIds); selection.clear(); }}><Trash2 className="size-4" /></Button>
                </div>
              )}
            </>
          ) : (
            <>
              <Color label="Slide background" theme={theme} value={slide.bg} disabled={readOnly} onChange={(v) => setSlideBg(doc, slide.id, v)} />
              <div className="space-y-2">
                <label className="block text-xs text-ink-3">Transition
                  <select aria-label="Transition" value={slide.transition.kind} disabled={readOnly}
                    onChange={(e) => setTransition(doc, [slide.id], { kind: e.target.value as TransitionKind, ms: slide.transition.ms })}
                    className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink">
                    {TRANSITION_KINDS.map((k) => <option key={k} value={k}>{TRANSITION_LABELS[k]}</option>)}
                  </select>
                </label>
                <label className="block text-xs text-ink-3">Duration (ms)
                  <DurationField key={slide.id} value={slide.transition.ms} disabled={readOnly || slide.transition.kind === "none"} onCommit={(ms) => setTransition(doc, [slide.id], { kind: slide.transition.kind, ms })} />
                </label>
                <Button type="button" size="sm" variant="outline" disabled={readOnly} onClick={() => setTransition(doc, deck.map((d) => d.id), slide.transition)}>Apply to all slides</Button>
              </div>
              {animated.length > 0 && (
                <div className="space-y-1">
                  <div className="text-xs text-ink-3">Animation order</div>
                  <ol className="space-y-1">
                    {animated.map((e, i) => (
                      <li key={e.id} data-anim-row className="flex items-center gap-1 rounded border border-border px-1.5 py-1 text-xs">
                        <button type="button" className="min-w-0 flex-1 truncate text-left" onClick={() => selection.set([e.id])}>{i + 1}. {elementLabel(e)} · {ANIM_LABELS[e.anim!.kind]}</button>
                        <Button type="button" size="sm" variant="ghost" aria-label="Move earlier" disabled={readOnly || i === 0} onClick={() => moveAnim(doc, slide.id, e.id, -1)}><ArrowUp className="size-3" /></Button>
                        <Button type="button" size="sm" variant="ghost" aria-label="Move later" disabled={readOnly || i === animated.length - 1} onClick={() => moveAnim(doc, slide.id, e.id, 1)}><ArrowDown className="size-3" /></Button>
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </>
          )}
        </>);

  return (
    <div className={cn("flex h-full min-h-0 flex-col", slideFontsClass)} onKeyDown={onKey} onCopy={onCopy} onCut={onCut} onPaste={onPaste} tabIndex={-1}>
      <div className="flex flex-wrap items-center gap-1 border-b border-border px-3 py-1.5" role="toolbar" aria-label="Slide tools">
        {tool("Undo", Undo2, () => history.undo(), history.undoStack.length === 0)}
        {tool("Redo", Redo2, () => history.redo(), history.redoStack.length === 0)}
        <span className="mx-1 h-5 w-px bg-border" aria-hidden />
        {tool("Add text box", Type, () => add("text"))}
        {tool("Add rectangle", Square, () => add("rect"))}
        {tool("Add ellipse", Circle, () => add("ellipse"))}
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button type="button" variant="ghost" size="sm" aria-label="Add shape" title="Add shape" disabled={readOnly}><Shapes className="size-4" /></Button></DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {SHAPES.map((sh) => <DropdownMenuItem key={sh.id} onSelect={() => add("shape", { shape: sh.id })}>{sh.name}</DropdownMenuItem>)}
          </DropdownMenuContent>
        </DropdownMenu>
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button type="button" variant="ghost" size="sm" aria-label="Add line" title="Add line" disabled={readOnly}><Minus className="size-4" /></Button></DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onSelect={() => add("line")}>Line</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => add("line", { arrowEnd: true })}>Arrow</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => add("line", { arrowStart: true, arrowEnd: true })}>Double arrow</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => add("line", { dash: true })}>Dashed line</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {<Button type="button" variant="ghost" size="sm" aria-label="Add image" title="Add image" disabled={readOnly || upload.isPending} onClick={() => imageInput.current?.click()}><ImageIcon className="size-4" /></Button>}
        <Button type="button" variant="ghost" size="sm" aria-label="Add chart" title="Add chart" disabled={readOnly} onClick={() => { const id = addChart(doc, slide.id); if (id) selection.set([id]); }}><BarChart3 className="size-4" /></Button>
        <Button type="button" variant="ghost" size="sm" aria-label="Add table" title="Add table" disabled={readOnly} onClick={addNewTable}><TableIcon className="size-4" /></Button>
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
        <ArrangeMenu selected={selEls.length} disabled={readOnly} onAlign={onAlign} onDistribute={onDistribute} />
        <input ref={imageInput} type="file" hidden accept={IMAGE_TYPES.join(",")} aria-label="Choose an image" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void addImage(f); }} />
        <Button type="button" variant={commentsOpen ? "secondary" : "ghost"} size="sm" aria-label="Comments" aria-describedby={openTotal > 0 ? "comments-badge-text" : undefined} aria-pressed={commentsOpen} title="Comments" onClick={() => setCommentsOpen((v) => !v)} className="relative">
          <MessageSquare className="size-4" />
          {openTotal > 0 && <span id="comments-badge-text" className="sr-only">{`${openTotal} open comments`}</span>}
          {openTotal > 0 && <span aria-hidden="true" data-comment-badge={openTotal} className="absolute -right-1 -top-1 min-w-4 rounded-full bg-primary px-1 text-[10px] leading-4 text-primary-foreground">{openTotal}</span>}
        </Button>
        <Button type="button" variant="ghost" size="sm" aria-label="Export as PowerPoint" title="Export as .pptx" onClick={() => void exportPptx(deck, file.name, fetchImageData, theme.id).then((b) => { downloadBlob(b, withExtension(file.name, ".pptx")); const left = leftOutOfPptx(deck, visibleComments(readComments(doc), slideIds(doc)).length); if (left.length) toast.info(`Left out of the .pptx: ${left.join(", ")}`); }).catch(() => toast.error("Could not export this deck."))}><Download className="size-4" /></Button>
        <span className="ml-auto text-xs text-ink-3" role="status">{readOnly ? "View only" : status === "connected" ? "Saved live" : status}</span>
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button type="button" size="sm" aria-label="Present"><Play className="size-4" /> Present <ChevronDown className="size-3" /></Button></DropdownMenuTrigger>
          {/* The presentation takes focus when it opens; the menu must not hand it back to its button, or Escape and the arrow keys would miss. */}
          <DropdownMenuContent align="end" onCloseAutoFocus={(e) => e.preventDefault()}>
            <DropdownMenuItem onSelect={() => setPresentMode({ kind: "single", start: 0 })}>Present</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setPresentMode({ kind: "single", start: index })}>From current slide</DropdownMenuItem>
            <DropdownMenuItem onSelect={openPresenter}>Presenter view</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {editing && richEd && !readOnly && <FormatBar editor={richEd} theme={theme} baseSize={slide?.elements.find((x) => x.id === editing)?.fontSize} />}

      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <nav aria-label="Slides" className="shrink-0 overflow-x-auto border-b border-border p-2 md:w-48 md:overflow-y-auto md:overflow-x-hidden md:border-b-0 md:border-r">
          <ol className="flex gap-2 md:block md:space-y-2">
            {deck.map((s, i) => (
              <li key={s.id} className="shrink-0 md:shrink" draggable={!readOnly} onDragStart={() => setDragFrom(i)} onDragOver={(e) => { if (dragFrom !== null) e.preventDefault(); }}
                onDrop={() => { if (dragFrom !== null) moveSlide(doc, dragFrom, i); setDragFrom(null); setIndex(i); }}>
                <button type="button" onClick={() => setIndex(i)} aria-label={`Slide ${i + 1}`} aria-describedby={(counts.get(s.id) ?? 0) > 0 ? `slide-comments-${s.id}` : undefined} aria-current={i === index}
                  className={cn("relative flex w-full items-start gap-1.5 rounded-md p-1 text-left", i === index ? "bg-raised ring-2 ring-ring/60" : "hover:bg-raised/60")}>
                  <span className="w-4 shrink-0 pt-1 text-right text-[11px] text-ink-3">{i + 1}</span>
                  {(counts.get(s.id) ?? 0) > 0 && <span id={`slide-comments-${s.id}`} className="sr-only">{`${counts.get(s.id)} open comments`}</span>}
                  {(counts.get(s.id) ?? 0) > 0 && <span aria-hidden="true" data-comment-badge={counts.get(s.id)} className="absolute right-1 top-1 min-w-4 rounded-full bg-primary px-1 text-center text-[10px] leading-4 text-primary-foreground">{counts.get(s.id)}</span>}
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
                  {LAYOUTS.map((l) => <DropdownMenuItem key={l.id} onSelect={() => { if (addSlide(doc, index, l.id)) setIndex(index + 1); }}>{l.name}</DropdownMenuItem>)}
                </DropdownMenuContent>
              </DropdownMenu>
              <Button type="button" variant="outline" size="sm" aria-label="Duplicate slide" onClick={() => { if (duplicateSlide(doc, slide.id)) setIndex(index + 1); }}><Copy className="size-4" /></Button>
              <Button type="button" variant="outline" size="sm" aria-label="Delete slide" disabled={deck.length <= 1} onClick={() => deleteSlide(doc, slide.id)}><Trash2 className="size-4" /></Button>
            </div>
          )}
        </nav>

        <div className="flex min-w-0 flex-1 flex-col">
          <div ref={setStageBox} className="flex min-h-0 flex-1 items-center justify-center overflow-auto bg-raised/50 p-4" onPointerDown={(ev) => {
            if ((ev.target as Element).closest?.("[data-rich-editor], [data-table-editor]")) return; // a click inside the open editor is for the editor
            if (!ev.shiftKey) selection.clear(); setEditing(null);
          }}>
            <div ref={stageRef} className="shadow-lg ring-1 ring-border" style={{ width: SLIDE_W * scale, height: SLIDE_H * scale }} data-testid="stage" onPointerMove={moveGesture} onPointerUp={endGesture} onPointerCancel={() => { setGesture(null); setMarquee(null); setCropDrag(null); }}
              onPointerDown={(ev) => { if (editing) return; capture(ev.currentTarget as HTMLElement, ev.pointerId); const p = toSlide(ev); setMarquee({ x0: p.x, y0: p.y, x1: p.x, y1: p.y, shift: ev.shiftKey }); }}>
              <SlideView slide={{ ...slide, elements: [] }} theme={theme} scale={scale} imageUrl={imageUrl}>
                {slide.elements.map((raw) => {
                  const e = shown(raw); const isSel = selIds.includes(e.id); const isEditing = e.id === editing;
                  return (
                    <div key={e.id}>
                      {isEditing && e.type === "table" && e.table ? (
                        <TableEditor table={e.table} theme={theme} w={e.w} h={e.h} color={e.color} fontSize={e.fontSize} editable={!readOnly}
                          style={{ position: "absolute", left: e.x, top: e.y, background: resolveColor(slide.bg, theme) }}
                          active={cell} onActive={setCell} onCell={(r, c, t) => setCellText(doc, slide.id, e.id, r, c, t)} onExit={() => setEditing(null)}
                          onTab={(r, c, back) => {
                            const cols = e.table!.colW.length, rows = e.table!.rows.length, i = r * cols + c + (back ? -1 : 1);
                            if (i < 0) return;
                            if (i >= rows * cols) { insertTableRow(doc, slide.id, e.id, rows); setCell({ r: rows, c: 0 }); return; }
                            setCell({ r: Math.floor(i / cols), c: i % cols });
                          }} />
                      ) : isEditing && richFragment(doc, slide.id, e.id) ? (
                        <RichEditor fragment={richFragment(doc, slide.id, e.id)!} provider={session.provider} editable={!readOnly}
                          user={{ id: me.id, name: me.display_name, color: `var(--seat-${seatForUser(me.id)})` }}
                          onReady={setRichEd} onExit={() => setEditing(null)} onClose={() => mirrorRichText(doc, slide.id, e.id)}
                          style={{ position: "absolute", left: e.x, top: e.y, width: e.w, minHeight: Math.max(e.h, 40), boxSizing: "border-box", ...textStyle(e, theme), ...themeVars(theme), background: resolveColor(slide.bg, theme), outline: "2px solid #3b82f6", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }} />
                      ) : (
                        <div onPointerDown={(ev) => begin(ev, raw, "move")} onDoubleClick={() => { if (e.type === "text") startEditing(e.id); else if (e.type === "table") startTableEditing(e.id); }} style={{ cursor: readOnly ? "default" : "move", touchAction: "none" }}>
                          <ElementView e={e} theme={theme} imageUrl={imageUrl} prompts={!readOnly} />
                          {/* A wider hit area so thin lines can be picked up. */}
                          <div style={{ position: "absolute", left: e.x, top: e.y - (e.type === "line" ? 10 : 0), width: e.w, height: e.type === "line" ? 20 : e.h }} data-element={e.id} />
                        </div>
                      )}
                      {cropFor === e.id && selected === e.id && !readOnly && e.type === "image" && (
                        <div style={{ position: "absolute", left: e.x, top: e.y, width: e.w, height: e.h, pointerEvents: "none", transform: e.rot ? `rotate(${e.rot}deg)` : undefined }}>
                          {(["l", "t", "r", "b"] as CropEdge[]).map((edge) => {
                            const horiz = edge === "l" || edge === "r", thick = 8 / scale, len = 36 / scale;
                            return (
                              <div key={edge} role="presentation" data-crop-edge={edge} title="Drag to crop" onPointerDown={(ev) => beginCrop(ev, raw, edge)}
                                style={{ pointerEvents: "auto", position: "absolute", touchAction: "none", background: "#111", border: `${1 / scale}px solid #fff`, cursor: horiz ? "ew-resize" : "ns-resize",
                                  width: horiz ? thick : len, height: horiz ? len : thick,
                                  left: edge === "l" ? -thick / 2 : edge === "r" ? e.w - thick / 2 : e.w / 2 - len / 2, top: edge === "t" ? -thick / 2 : edge === "b" ? e.h - thick / 2 : e.h / 2 - len / 2 }} />
                            );
                          })}
                        </div>
                      )}
                      {isSel && !isEditing && (
                        <div style={{ position: "absolute", left: e.x, top: e.y, width: e.w, height: e.h, outline: "2px solid #3b82f6", pointerEvents: "none", transform: e.rot ? `rotate(${e.rot}deg)` : undefined }} />
                      )}
                    </div>
                  );
                })}
                {liveBounds && !editing && !readOnly && !(cropFor && cropFor === selected) && (
                  <div data-handles style={{ position: "absolute", left: 0, top: 0, width: SLIDE_W, height: SLIDE_H, pointerEvents: "none", ...(selected && selEls[0].rot ? { transform: `rotate(${shown(selEls[0]).rot}deg)`, transformOrigin: `${liveBounds.x + liveBounds.w / 2}px ${liveBounds.y + liveBounds.h / 2}px` } : {}) }}>
                    {selEls.length > 1 && <div style={{ position: "absolute", left: liveBounds.x, top: liveBounds.y, width: liveBounds.w, height: liveBounds.h, outline: `${1 / scale}px dashed #3b82f6`, pointerEvents: "none" }} />}
                    {selected && (
                      <div role="presentation" data-handle="rotate" title="Rotate (Shift: 15° steps)" onPointerDown={(ev) => begin(ev, selEls[0], "rotate")}
                        style={{ pointerEvents: "auto", position: "absolute", touchAction: "none", left: liveBounds.x + liveBounds.w / 2 - HANDLE / 2 / scale, top: liveBounds.y - (HANDLE * 2.5) / scale, width: HANDLE / scale, height: HANDLE / scale, borderRadius: "50%", background: "#3b82f6", border: `${2 / scale}px solid #fff`, cursor: "grab", display: "grid", placeItems: "center" }}>
                        <RotateCw style={{ width: (HANDLE * 0.7) / scale, height: (HANDLE * 0.7) / scale, color: "#fff" }} aria-hidden />
                      </div>
                    )}
                    {(["nw", "ne", "sw", "se"] as Handle[]).map((h) => (
                      <div key={h} role="presentation" data-handle={h} onPointerDown={(ev) => begin(ev, selEls[0], h)}
                        style={{ pointerEvents: "auto", position: "absolute", touchAction: "none", width: HANDLE / scale, height: HANDLE / scale, background: "#fff", border: `${2 / scale}px solid #3b82f6`, left: (h.includes("w") ? liveBounds.x : liveBounds.x + liveBounds.w) - HANDLE / 2 / scale, top: (h.includes("n") ? liveBounds.y : liveBounds.y + liveBounds.h) - HANDLE / 2 / scale, cursor: `${h}-resize` }} />
                    ))}
                  </div>
                )}
                <PeerSelections peers={peers} slideId={slide.id} elements={slide.elements} scale={scale} />
                {gesture?.guides.map((g, i) => (
                  <div key={i} data-guide={g.axis} style={{ position: "absolute", pointerEvents: "none", background: "#f43f5e", ...(g.axis === "x" ? { left: g.at - 0.5 / scale, top: 0, width: 1 / scale, height: SLIDE_H } : { top: g.at - 0.5 / scale, left: 0, height: 1 / scale, width: SLIDE_W }) }} />
                ))}
                {marquee && (
                  <div data-marquee style={{ position: "absolute", left: Math.min(marquee.x0, marquee.x1), top: Math.min(marquee.y0, marquee.y1), width: Math.abs(marquee.x1 - marquee.x0), height: Math.abs(marquee.y1 - marquee.y0), border: `${1 / scale}px dashed #3b82f6`, background: "rgba(59,130,246,0.08)", pointerEvents: "none" }} />
                )}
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
            <summary className="cursor-pointer py-1 text-xs font-medium text-ink-2">{commentsOpen ? `Comments (${shownComments.length})` : selEls.length > 1 ? `Edit ${selEls.length} elements` : sel ? `Edit ${sel.type}` : "Slide background"}</summary>
            <div className="space-y-3 pt-2">{commentsOpen ? commentsPane : inspector}</div>
          </details>
        </div>

        <aside aria-label="Properties" className="hidden w-56 shrink-0 space-y-3 overflow-y-auto border-l border-border p-3 text-sm lg:block">{commentsOpen ? commentsPane : inspector}</aside>
      </div>
      {presentMode?.kind === "single" && <Present slides={deck} theme={theme} start={presentMode.start} onExit={() => setPresentMode(null)} imageUrl={imageUrl} />}
      {presentMode?.kind === "presenter" && <PresenterSession fileId={file.id} slides={deck} theme={theme} start={presentMode.start} onExit={() => setPresentMode(null)} imageUrl={imageUrl} />}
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

const TRANSITION_LABELS: Record<TransitionKind, string> = { none: "None", fade: "Fade", slide: "Slide", zoom: "Zoom" };
const ANIM_LABELS: Record<AnimKind, string> = { appear: "Appear", fade: "Fade in", "fly-left": "Fly in from left", "fly-right": "Fly in from right", "fly-up": "Fly in from below", zoom: "Zoom in" };
const elementLabel = (e: SlideElement) => (e.text.trim() ? e.text.trim().slice(0, 24) : e.type);

/** Milliseconds, typed freely and written once on Enter or blur, clamped to the allowed range. */
function DurationField({ value, disabled, onCommit }: { value: number; disabled?: boolean; onCommit: (ms: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft !== null && draft.trim() !== "" && Number.isFinite(Number(draft))) {
      const ms = Math.round(Math.min(MOTION_MS.max, Math.max(MOTION_MS.min, Number(draft))));
      if (ms !== value) onCommit(ms);
    }
    setDraft(null);
  };
  return (
    <input type="text" inputMode="numeric" aria-label="Duration" value={draft ?? String(value)} disabled={disabled}
      onChange={(e) => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } else if (e.key === "Escape") { e.stopPropagation(); setDraft(null); } }}
      className="mt-1 w-full rounded border border-border bg-panel px-2 py-1 text-sm text-ink disabled:opacity-50" />
  );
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
