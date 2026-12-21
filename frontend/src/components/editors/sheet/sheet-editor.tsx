"use client";

import { BarChart3, Calendar, ChevronDown, DollarSign, Download, Eye, Hash, Percent, Redo2, Tag, Type, Undo2 } from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { toast } from "sonner";
import type { YMapEvent } from "yjs";
import { useMe } from "@/api/auth";
import { COLUMN_TYPES, type ColumnType } from "@/api/sheetTypes";
import type { FileEntry } from "@/api/workspaces";
import { ErrorState } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuSeparator, ContextMenuTrigger } from "@/components/ui/context-menu";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { usePageMeta } from "@/hooks/use-page-meta";
import { usePeers } from "@/lib/collab/awareness";
import { useCollab, type CollabSession } from "@/lib/collab/session";
import { rowsToCsv } from "@/lib/csv";
import { downloadText, withExtension } from "@/lib/download";
import { cellKey, columnName, COLS, parseKey, ROWS, SheetEngine } from "@/lib/formula";
import { takePendingImport } from "@/lib/pendingImport";
import { seatColor, seatForUser } from "@/lib/seats";
import { applyCells, bindSheet, createSheetHistory, applyStructure, DEFAULT_COL_WIDTH, editSheet, readCharts, readSize, readStructureInput, setColumnWidth, setRowHeight, writeCell } from "@/lib/sheet";
import { fillRange, type FillDirection } from "@/lib/sheet-fill";
import { copyPayload, parseSheetPayload, parseTsv, planPaste, SHEET_MIME, toTsv } from "@/lib/sheet-clipboard";
import { inRange, rangeLabel, rangeOf, type Range } from "@/lib/sheet-range";
import { useStructureNotices, publishStructureNote } from "@/lib/sheet-notices";
import { shiftFormula } from "@/lib/sheet-refs";
import { describeOp, planStructure, type StructureOp } from "@/lib/sheet-structure";
import { cn } from "@/lib/utils";
import { ChartPanel } from "./chart-panel";
import { alignsRight, formatCell, STATUS_TONE } from "./format";
import { ResizeHandle } from "./resize-handle";

const ICONS: Record<ColumnType, React.ElementType> = { text: Type, number: Hash, currency: DollarSign, percent: Percent, date: Calendar, status: Tag };
const TONE = { success: "bg-success/15 text-success", info: "bg-info/15 text-info", warning: "bg-warning/20 text-warning", danger: "bg-danger/15 text-danger" } as const;
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

type Pos = { row: number; col: number };
type Peer = ReturnType<typeof usePeers>[number];

/** What a cell calls on a mouse or key event. One stable object, refreshed after each render, so memoised cells never re-render for a new closure. */
interface CellApi {
  down: (r: number, c: number, e: React.MouseEvent) => void;
  over: (r: number, c: number) => void;
  dbl: (r: number, c: number) => void;
  editChange: (value: string) => void;
  editBlur: () => void;
  editKey: (e: React.KeyboardEvent) => void;
  startFill: (e: React.MouseEvent) => void;
  endDrag: () => void;
}

/** One grid cell. Memoised: dragging a block re-renders only the cells whose state changed. */
const Cell = memo(function Cell({ r, c, display, t, inBlock, active, cut, handle, editValue, ownColor, peer, api }: {
  r: number; c: number; display: string; t: ColumnType; inBlock: boolean; active: boolean; cut: boolean; handle: boolean; editValue: string | null; ownColor: string; peer: Peer | undefined; api: React.RefObject<CellApi | null>;
}) {
  const key = cellKey(c, r);
  const shown = formatCell(display, t);
  const err = shown.startsWith("#");
  return (
    <td role="gridcell" data-r={r} data-c={c} aria-selected={inBlock} data-cut={cut || undefined} onMouseDown={(e) => api.current?.down(r, c, e)} onMouseOver={() => api.current?.over(r, c)} onDoubleClick={() => api.current?.dbl(r, c)}
      style={active ? { outline: `2px solid ${ownColor}`, outlineOffset: -2 } : cut ? { outline: `2px dashed ${ownColor}`, outlineOffset: -2 } : peer ? { outline: `2px solid ${seatColor(peer.seat)}`, outlineOffset: -2 } : undefined}
      className={cn("relative max-w-0 truncate border-b border-r border-border bg-panel px-2", inBlock && !active && "bg-azure/10", alignsRight(t, shown) && "text-right font-mono text-[13px]", err && "text-danger")}>
      {editValue !== null ? (
        <input autoFocus aria-label={`Edit ${key}`} className={cn("absolute inset-0 z-10 w-full select-text bg-panel px-2 font-mono text-[13px] text-ink outline-none", alignsRight(t, shown) && "text-right")}
          value={editValue} onChange={(e) => api.current?.editChange(e.target.value)} onBlur={() => api.current?.editBlur()} onKeyDown={(e) => api.current?.editKey(e)} />
      ) : t === "status" && shown ? (
        <span className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", TONE[STATUS_TONE[shown] ?? "info"])}>{shown}</span>
      ) : shown}
      {handle && editValue === null && (
        <span role="presentation" aria-label="Fill handle" data-fill-handle className="absolute bottom-0 right-0 z-20 size-2 cursor-crosshair border border-panel bg-azure"
          onMouseDown={(e) => { e.stopPropagation(); e.preventDefault(); api.current?.startFill(e); }} />
      )}
      {peer && <span className="pointer-events-none absolute -top-px right-0 z-10 -translate-y-full rounded-sm px-1 text-[10px] font-medium leading-4 text-on-fill" style={{ background: seatColor(peer.seat) }}>{peer.name.split(" ")[0]}</span>}
    </td>
  );
});

/** The table is as wide as its columns: 48 px of row numbers, then each column's width (a CSS variable set from the stored sizes, else the default). */
const TABLE_WIDTH = `calc(48px + ${Array.from({ length: COLS }, (_, c) => `var(--col-${columnName(c)}, ${DEFAULT_COL_WIDTH}px)`).join(" + ")})`;

/** `src` extended by `count` cells in `dir`. */
const grow = (src: Range, dir: FillDirection, count: number): Range => ({
  c0: dir === "left" ? src.c0 - count : src.c0, c1: dir === "right" ? src.c1 + count : src.c1,
  r0: dir === "up" ? src.r0 - count : src.r0, r1: dir === "down" ? src.r1 + count : src.r1,
});

function Surface({ session, file, synced, status }: { session: CollabSession; file: FileEntry; synced: boolean; status: string }) {
  const me = useMe().data!;
  const peers = usePeers(session.provider);
  const cells = useMemo(() => session.doc.getMap<string>("cells"), [session]);
  const typeMap = useMemo(() => session.doc.getMap<string>("columnTypes"), [session]);
  // No destroy(): React's dev double-mount would leave a destroyed manager that tracks nothing (Undo stayed disabled). It listens only to this doc's maps, which go away with the session.
  const chartList = useMemo(() => session.doc.getArray<unknown>("charts"), [session]);
  const widthMap = useMemo(() => session.doc.getMap<number>("colWidths"), [session]);
  const heightMap = useMemo(() => session.doc.getMap<number>("rowHeights"), [session]);
  const history = useMemo(() => createSheetHistory(cells, typeMap, chartList, [widthMap, heightMap]), [cells, typeMap, chartList, widthMap, heightMap]);
  const [chartsPref, setChartsPref] = useState<boolean | null>(null); // null: follow whether the sheet has charts
  // A sheet's charts are shown as soon as it has any: they are part of what the sheet says, not a tool to go looking for.
  const chartsOpen = chartsPref ?? (synced && readCharts(session.doc).length > 0);
  const engine = useMemo(() => new SheetEngine(), []); // no destroy: React's dev double-mount would break it

  // Keep the engine and the grid in step with the shared map; `version` re-renders on every change.
  const store = useMemo(() => {
    let version = 0;
    return {
      subscribe(cb: () => void) {
        const unbind = bindSheet(cells, engine, () => { version++; cb(); });
        const onType = () => { version++; cb(); };
        typeMap.observe(onType); widthMap.observe(onType); heightMap.observe(onType);
        version++; // the initial load happened inside bindSheet
        return () => { unbind(); typeMap.unobserve(onType); widthMap.unobserve(onType); heightMap.unobserve(onType); };
      },
      get: () => version,
    };
  }, [cells, typeMap, widthMap, heightMap, engine]);
  useSyncExternalStore(store.subscribe, store.get, () => 0);
  // Re-render when the undo stacks change so the toolbar buttons enable and disable.
  const historyVersion = useRef(0);
  const historyStore = useMemo(() => {
    const bump = (cb: () => void) => () => { historyVersion.current++; cb(); };
    return {
      subscribe(cb: () => void) {
        const f = bump(cb);
        history.on("stack-item-added", f); history.on("stack-item-popped", f); history.on("stack-cleared", f);
        return () => { history.off("stack-item-added", f); history.off("stack-item-popped", f); history.off("stack-cleared", f); };
      },
      get: () => historyVersion.current,
    };
  }, [history]);
  useSyncExternalStore(historyStore.subscribe, historyStore.get, () => 0);

  // The active cell is the anchor; the selection is the rectangle from the anchor to the head.
  const [anchor, setAnchor] = useState<Pos>({ row: 0, col: 0 });
  const [head, setHead] = useState<Pos>({ row: 0, col: 0 });
  const sel = anchor;
  const range = useMemo(() => rangeOf(anchor, head), [anchor, head]);
  const isBlock = range.c0 !== range.c1 || range.r0 !== range.r1;
  const dragging = useRef(false);
  // A cut keeps its source on screen (dashed) until the paste lands; `payload` proves the clipboard still holds this very cut.
  const [cutRange, setCutRange] = useState<Range | null>(null);
  const pendingCut = useRef<{ range: Range; payload: string } | null>(null);
  // Dragging the corner handle: the block being extended, which way, and by how many cells so far.
  const fillDrag = useRef<{ src: Range; dir: FillDirection | null; count: number } | null>(null);
  const [fillPreview, setFillPreview] = useState<Range | null>(null);
  const [edit, setEdit] = useState<{ pos: Pos; value: string } | null>(null);
  const grid = useRef<HTMLDivElement>(null);
  const tableEl = useRef<HTMLTableElement>(null);
  const readOnly = session.readOnly;
  const selKey = cellKey(sel.col, sel.row);

  // Who this is, for the others: their markers, avatars and notes name people from this field.
  useEffect(() => { session.provider.setAwarenessField("user", { id: me.id, name: me.display_name }); }, [session, me.id, me.display_name]);
  useEffect(() => { session.provider.setAwarenessField("cell", selKey); }, [session, selKey]);
  usePageMeta({ title: file.name, kind: "sheet", peers: [{ id: me.id, name: me.display_name, seat: seatForUser(me.id) }, ...peers] });

  // An imported CSV is written once, into the empty sheet, by whoever opens the new file first.
  useEffect(() => {
    if (!synced || readOnly || cells.size > 0) return;
    const pending = takePendingImport(file.id, "sheet");
    if (pending) session.doc.transact(() => pending.cells.forEach(([k, v]) => writeCell(cells, k, v)));
  }, [synced, readOnly, cells, session, file.id]);

  const typeOf = (col: number): ColumnType => (COLUMN_TYPES as string[]).includes(typeMap.get(columnName(col)) ?? "") ? (typeMap.get(columnName(col)) as ColumnType) : "text";
  const peerAt = (key: string) => peers.find((p) => p.cell === key);

  const clampPos = (p: Pos): Pos => ({ row: Math.max(0, Math.min(ROWS - 1, p.row)), col: Math.max(0, Math.min(COLS - 1, p.col)) });
  const moveTo = (p: Pos) => { setAnchor(p); setHead(p); };
  const move = (dr: number, dc: number) => moveTo(clampPos({ row: anchor.row + dr, col: anchor.col + dc }));
  const extend = (dr: number, dc: number) => setHead(clampPos({ row: head.row + dr, col: head.col + dc }));
  const clearBlock = () => {
    const keys: string[] = [];
    for (let r = range.r0; r <= range.r1; r++) for (let c = range.c0; c <= range.c1; c++) keys.push(cellKey(c, r));
    applyCells(session.doc, cells, [], keys);
  };
  const commit = (to?: [number, number]) => {
    if (edit && !readOnly) writeCell(cells, cellKey(edit.pos.col, edit.pos.row), edit.value);
    setEdit(null);
    if (to) move(to[0], to[1]);
    requestAnimationFrame(() => grid.current?.focus());
  };
  const startEdit = (pos: Pos, value: string) => { if (!readOnly) setEdit({ pos, value }); };

  // Sizes: a drag only touches the DOM; the size is written once, on release.
  const previewCol = (letter: string, px: number) => tableEl.current?.style.setProperty(`--col-${letter}`, `${px}px`);
  const previewRow = (row: number, px: number) => { const tr = tableEl.current?.tBodies[0]?.rows[row]; if (tr) tr.style.height = `${px}px`; };
  const sizeVars: Record<string, string> = {};
  for (const [k, v] of widthMap) if (/^[A-Z]$/.test(k)) sizeVars[`--col-${k}`] = `${readSize(v, "col")}px`;

  const dropCut = () => { pendingCut.current = null; setCutRange(null); };

  // Insert and delete rows and columns: one undoable step, then tell the others.
  const [menu, setMenu] = useState<{ rows: [number, number] | null; cols: [number, number] | null } | null>(null);
  useStructureNotices(session.provider, (who, text) => toast.info(`${who} ${text}`));
  const runStructure = (op: StructureOp) => {
    if (readOnly) return;
    if (edit) commit(); // what is being typed is written first, so it moves with the rest
    dropCut();
    const plan = planStructure(readStructureInput(session.doc), op);
    if ("refused" in plan) { toast.error(plan.refused); return false; }
    applyStructure(session.doc, plan);
    const n = Math.min(op.count, op.axis === "row" ? ROWS : COLS);
    if (op.kind === "insert") {
      if (op.axis === "row") { setAnchor({ row: op.at, col: 0 }); setHead({ row: Math.min(op.at + n - 1, ROWS - 1), col: COLS - 1 }); }
      else { setAnchor({ row: 0, col: op.at }); setHead({ row: ROWS - 1, col: Math.min(op.at + n - 1, COLS - 1) }); }
    } else {
      moveTo(op.axis === "row" ? { row: Math.min(op.at, ROWS - 1), col: anchor.col } : { row: anchor.row, col: Math.min(op.at, COLS - 1) });
    }
    publishStructureNote(session.provider, describeOp({ ...op, count: n }));
    const parts: string[] = [];
    const gone = plan.charts.removed.length;
    if (gone) parts.push(`${gone} ${gone === 1 ? "chart was" : "charts were"} removed because the data ${gone === 1 ? "it" : "they"} showed was deleted`);
    if (plan.offGrid) parts.push(`${plan.offGrid} ${plan.offGrid === 1 ? "reference became" : "references became"} #REF!`);
    if (parts.length) toast.warning(parts.join(". "));
    return true;
  };
  /** Which rows and columns a right-click means: a block it lands in keeps the block, anything else moves the selection first. */
  const onContextTarget = (e: React.MouseEvent) => {
    const el = e.target as Element;
    const td = el.closest<HTMLElement>("td[data-r]");
    const rowTh = el.closest<HTMLElement>("th[data-row-header]");
    const colTh = el.closest<HTMLElement>("th[data-col-header]");
    if (readOnly || edit) return; // the trigger is off: the browser's own menu (paste, copy) stays
    if (!(td || rowTh || colTh)) { e.preventDefault(); setMenu(null); return; }
    if (td) {
      const r = Number(td.dataset.r), c = Number(td.dataset.c);
      const rg: Range = inRange(range, r, c) ? range : { r0: r, r1: r, c0: c, c1: c };
      if (rg !== range) moveTo({ row: r, col: c });
      setMenu({ rows: [rg.r0, rg.r1], cols: [rg.c0, rg.c1] });
    } else if (rowTh) {
      const r = Number(rowTh.dataset.rowHeader);
      const inside = isBlock && r >= range.r0 && r <= range.r1;
      if (!inside) moveTo({ row: r, col: anchor.col });
      setMenu({ rows: inside ? [range.r0, range.r1] : [r, r], cols: null });
    } else if (colTh) {
      const c = Number(colTh.dataset.colHeader);
      const inside = isBlock && c >= range.c0 && c <= range.c1;
      if (!inside) moveTo({ row: anchor.row, col: c });
      setMenu({ rows: null, cols: inside ? [range.c0, range.c1] : [c, c] });
    }
  };
  const noun = (n: number, one: string) => (n === 1 ? one : `${n} ${one}s`);
  const warn = (dropped: number, offGrid: number) => {
    const parts: string[] = [];
    if (dropped) parts.push(`${dropped} ${dropped === 1 ? "cell did not fit on the sheet and was" : "cells did not fit on the sheet and were"} left out`);
    if (offGrid) parts.push(`${offGrid} ${offGrid === 1 ? "reference became" : "references became"} #REF!`);
    if (parts.length) toast.warning(parts.join(". "));
  };
  const inField = (e: React.SyntheticEvent) => (e.target as Element).closest("input, textarea") !== null;
  const copyOut = (e: React.ClipboardEvent, cut: boolean) => {
    if (edit || inField(e) || !e.clipboardData) return;
    const rawRows: string[][] = [];
    const shown: string[][] = [];
    for (let r = range.r0; r <= range.r1; r++) {
      const raw: string[] = [];
      const text: string[] = [];
      for (let c = range.c0; c <= range.c1; c++) { raw.push(engine.raw(cellKey(c, r))); text.push(engine.display(cellKey(c, r))); }
      rawRows.push(raw); shown.push(text);
    }
    const payload = copyPayload(file.id, { origin: { c0: range.c0, r0: range.r0 }, rows: rawRows });
    e.clipboardData.setData("text/plain", toTsv(shown));
    e.clipboardData.setData(SHEET_MIME, payload);
    e.preventDefault();
    if (cut && !readOnly) { pendingCut.current = { range, payload }; setCutRange(range); } else dropCut();
  };
  const onPaste = (e: React.ClipboardEvent) => {
    if (readOnly || edit || inField(e) || !e.clipboardData) return;
    const raw = e.clipboardData.getData(SHEET_MIME);
    const parsed = raw ? parseSheetPayload(raw) : null;
    const rows = parsed ? [] : parseTsv(e.clipboardData.getData("text/plain"));
    if (!parsed && rows.length === 0) return;
    e.preventDefault();
    const cut = pendingCut.current;
    const moving = cut !== null && raw !== "" && raw === cut.payload;
    const plan = planPaste(parsed?.block ?? null, rows, { row: range.r0, col: range.c0 }, range, moving ? cut.range : undefined);
    const clears: string[] = [];
    if (cut && moving) {
      const written = new Set(plan.writes.map(([k]) => k));
      for (let r = cut.range.r0; r <= cut.range.r1; r++) for (let c = cut.range.c0; c <= cut.range.c1; c++) if (!written.has(cellKey(c, r))) clears.push(cellKey(c, r));
      dropCut();
    }
    applyCells(session.doc, cells, plan.writes, clears);
    let endRow = range.r0; let endCol = range.c0;
    for (const [k] of plan.writes) { const at = parseKey(k); if (at) { endRow = Math.max(endRow, at.row); endCol = Math.max(endCol, at.col); } }
    setAnchor({ row: range.r0, col: range.c0 }); setHead({ row: endRow, col: endCol });
    warn(plan.dropped, plan.offGrid);
  };
  /** Ctrl+D / Ctrl+R: copy the cell above (or to the left) into a single cell, or a block's first row (or column) over the rest. */
  const copyFill = (dir: "down" | "right") => {
    if (readOnly) return;
    const writes: [string, string][] = [];
    let off = 0;
    const put = (r: number, c: number, from: string, dr: number, dc: number) => { const sh = shiftFormula(from, dr, dc); off += sh.offGrid; writes.push([cellKey(c, r), sh.text]); };
    if (!isBlock) {
      if (dir === "down" && anchor.row > 0) put(anchor.row, anchor.col, engine.raw(cellKey(anchor.col, anchor.row - 1)), 1, 0);
      if (dir === "right" && anchor.col > 0) put(anchor.row, anchor.col, engine.raw(cellKey(anchor.col - 1, anchor.row)), 0, 1);
    } else if (dir === "down") {
      for (let c = range.c0; c <= range.c1; c++) for (let r = range.r0 + 1; r <= range.r1; r++) put(r, c, engine.raw(cellKey(c, range.r0)), r - range.r0, 0);
    } else {
      for (let r = range.r0; r <= range.r1; r++) for (let c = range.c0 + 1; c <= range.c1; c++) put(r, c, engine.raw(cellKey(range.c0, r)), 0, c - range.c0);
    }
    if (writes.length === 0) return;
    applyCells(session.doc, cells, writes);
    warn(0, off);
  };

  /** Write what extending `src` by `count` cells in `dir` produces, as one undo step, and grow the selection over it. */
  const commitFill = (src: Range, dir: FillDirection, count: number) => {
    const source: string[][] = [];
    for (let r = src.r0; r <= src.r1; r++) { const row: string[] = []; for (let c = src.c0; c <= src.c1; c++) row.push(engine.raw(cellKey(c, r))); source.push(row); }
    const { cells: filled, offGrid } = fillRange(source, count, dir);
    const writes: [string, string][] = [];
    filled.forEach((line, i) => line.forEach((value, j) => {
      const r = dir === "down" ? src.r1 + 1 + i : dir === "up" ? src.r0 - count + i : src.r0 + i;
      const c = dir === "right" ? src.c1 + 1 + j : dir === "left" ? src.c0 - count + j : src.c0 + j;
      writes.push([cellKey(c, r), value]);
    }));
    if (writes.length === 0) return;
    applyCells(session.doc, cells, writes);
    const grown = grow(src, dir, count);
    setAnchor({ row: grown.r0, col: grown.c0 }); setHead({ row: grown.r1, col: grown.c1 });
    warn(0, offGrid);
  };

  const undo = () => { if (!readOnly) history.undo(); };
  const redo = () => { if (!readOnly) history.redo(); };

  const onGridKey = (e: React.KeyboardEvent) => {
    if (edit) return;
    if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
    if (e.ctrlKey && !e.metaKey && !e.shiftKey && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); return; }
    const k = e.key.toLowerCase();
    // Ctrl only: Cmd+- and Cmd+= are how a Mac user zooms the browser.
    const mod = e.ctrlKey && !e.metaKey && !e.getModifierState("AltGraph");
    if (e.key === "ContextMenu" || (e.key === "F10" && e.shiftKey)) {
      // Open the menu where the active cell is, by sending the same event a right-click would.
      e.preventDefault();
      const td = grid.current?.querySelector<HTMLElement>(`td[data-r="${anchor.row}"][data-c="${anchor.col}"]`);
      const box = td?.getBoundingClientRect();
      td?.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: box ? box.left + 8 : 0, clientY: box ? box.top + 8 : 0 }));
      return;
    }
    if (mod && !readOnly && ((e.shiftKey && (e.key === "+" || e.key === "=")) || (!e.shiftKey && e.key === "-"))) {
      e.preventDefault();
      const rows = !e.altKey; // Alt switches from rows to columns
      const at = rows ? range.r0 : range.c0;
      const count = rows ? range.r1 - range.r0 + 1 : range.c1 - range.c0 + 1;
      const op: StructureOp = { axis: rows ? "row" : "col", kind: e.shiftKey ? "insert" : "delete", at, count };
      // A key press can be a slip (Ctrl+- also zooms out), so a delete by key says what went.
      if (runStructure(op) && op.kind === "delete") toast.info(`You ${describeOp(op)}. Ctrl+Z undoes it.`);
      return;
    }
    if ((k === "d" || k === "r") && !e.altKey && !e.shiftKey && (e.ctrlKey || (k === "d" && e.metaKey))) { e.preventDefault(); copyFill(k === "d" ? "down" : "right"); return; }
    const go = (dr: number, dc: number) => { e.preventDefault(); move(dr, dc); };
    if (e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey && e.key.startsWith("Arrow")) {
      e.preventDefault();
      extend(e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0, e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0);
      return;
    }
    if (e.key === "ArrowDown") go(1, 0); else if (e.key === "ArrowUp") go(-1, 0);
    else if (e.key === "ArrowRight" || (e.key === "Tab" && !e.shiftKey)) go(0, 1); else if (e.key === "ArrowLeft" || (e.key === "Tab" && e.shiftKey)) go(0, -1);
    else if (e.key === "Enter" || e.key === "F2") { e.preventDefault(); setHead(anchor); startEdit(sel, engine.raw(selKey)); }
    else if ((e.key === "Delete" || e.key === "Backspace") && !readOnly) { e.preventDefault(); clearBlock(); }
    else if (e.key === "Escape") { if (pendingCut.current) dropCut(); else if (isBlock) setHead(anchor); }
    else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey) { e.preventDefault(); setHead(anchor); startEdit(sel, e.key); }
  };
  // A cut is only good while its source is as it was: any write into it, ours or a peer's, cancels the cut.
  useEffect(() => {
    const onChange = (event: YMapEvent<string>) => {
      const cut = pendingCut.current;
      if (!cut) return;
      for (const key of event.keysChanged) {
        const at = parseKey(key);
        if (at && inRange(cut.range, at.row, at.col)) { pendingCut.current = null; setCutRange(null); return; }
      }
    };
    cells.observe(onChange);
    return () => cells.unobserve(onChange);
  }, [cells]);
  const api = useRef<CellApi | null>(null);
  useEffect(() => {
    api.current = {
      down: (r, c, e) => {
        if (e.button !== 0) return; // a right-click is for the menu, not a selection
        if (edit && edit.pos.row === r && edit.pos.col === c) return;
        if (edit) commit();
        if (e.shiftKey) setHead({ row: r, col: c }); else moveTo({ row: r, col: c });
        dragging.current = true;
      },
      over: (r, c) => {
        const f = fillDrag.current;
        if (f) {
          const s = f.src;
          const dr = r > s.r1 ? r - s.r1 : r < s.r0 ? r - s.r0 : 0;
          const dc = c > s.c1 ? c - s.c1 : c < s.c0 ? c - s.c0 : 0;
          if (dr === 0 && dc === 0) { f.dir = null; f.count = 0; setFillPreview(null); return; }
          const vertical = Math.abs(dr) >= Math.abs(dc);
          f.dir = vertical ? (dr > 0 ? "down" : "up") : dc > 0 ? "right" : "left";
          const room = f.dir === "down" ? ROWS - 1 - s.r1 : f.dir === "up" ? s.r0 : f.dir === "right" ? COLS - 1 - s.c1 : s.c0;
          f.count = Math.min(Math.abs(vertical ? dr : dc), room);
          setFillPreview(f.count > 0 ? grow(s, f.dir, f.count) : null);
        } else if (dragging.current) setHead({ row: r, col: c });
      },
      startFill: () => { if (!readOnly) fillDrag.current = { src: range, dir: null, count: 0 }; },
      endDrag: () => {
        dragging.current = false;
        const f = fillDrag.current;
        fillDrag.current = null;
        setFillPreview(null);
        if (f && f.dir && f.count > 0 && !readOnly) commitFill(f.src, f.dir, f.count);
      },
      dbl: (r, c) => startEdit({ row: r, col: c }, engine.raw(cellKey(c, r))),
      editChange: (value) => { if (edit) setEdit({ pos: edit.pos, value }); },
      editBlur: () => commit(),
      editKey: (e) => {
        if (e.key === "Enter") { e.preventDefault(); commit([1, 0]); }
        else if (e.key === "Tab") { e.preventDefault(); commit([0, e.shiftKey ? -1 : 1]); }
        else if (e.key === "Escape") { setEdit(null); grid.current?.focus(); }
      },
    };
  });
  useEffect(() => {
    const up = () => api.current?.endDrag();
    window.addEventListener("mouseup", up);
    return () => window.removeEventListener("mouseup", up);
  }, []);

  const ownColor = seatColor(seatForUser(me.id));
  const selRaw = engine.raw(selKey);
  const live = status === "connected";
  const rows = useMemo(() => Array.from({ length: ROWS }, (_, i) => i), []);
  const colIdx = useMemo(() => Array.from({ length: COLS }, (_, i) => i), []);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2 border-b border-border bg-background px-3 py-1.5">
        <span className="min-w-12 rounded border border-border bg-raised px-1.5 py-1 text-center font-mono text-xs text-ink-2" aria-label="Selected cell">{rangeLabel(range)}</span>
        <span className={cn("font-mono text-xs", selRaw.startsWith("=") ? "text-azure" : "text-ink-3")} aria-hidden>fx</span>
        <input aria-label="Formula bar" readOnly={readOnly} className="h-7 min-w-0 flex-1 rounded border border-transparent bg-transparent px-2 font-mono text-sm text-ink outline-none focus:border-ring"
          value={edit ? edit.value : selRaw}
          onFocus={() => !edit && startEdit(sel, selRaw)}
          onChange={(e) => setEdit({ pos: sel, value: e.target.value })}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit([1, 0]); } if (e.key === "Escape") { setEdit(null); grid.current?.focus(); } }}
          onBlur={() => edit && commit()} />
        {readOnly ? <span className="flex items-center gap-1.5 text-xs text-ink-2"><Eye className="size-3.5" aria-hidden /> View only</span> : (
          <div className="flex items-center">
            <Button size="sm" variant="ghost" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!history.canUndo()} onMouseDown={(e) => e.preventDefault()} onClick={() => { undo(); grid.current?.focus(); }}><Undo2 /></Button>
            <Button size="sm" variant="ghost" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!history.canRedo()} onMouseDown={(e) => e.preventDefault()} onClick={() => { redo(); grid.current?.focus(); }}><Redo2 /></Button>
          </div>
        )}
        <Button size="sm" variant="ghost" aria-label="Toggle charts" aria-pressed={chartsOpen} onClick={() => setChartsPref(!chartsOpen)}><BarChart3 /> Charts</Button>
        <Button size="sm" variant="ghost" onClick={() => downloadText(withExtension(file.name, ".csv"), rowsToCsv(engine.computedRows()), "text/csv")}><Download /> Export .csv</Button>
        <span className="hidden items-center gap-1.5 text-xs text-ink-3 sm:flex" role="status"><span aria-hidden className={cn("size-1.5 rounded-full", live && synced ? "bg-success" : "bg-warning")} />{live ? (synced ? "Live" : "Loading…") : status === "connecting" ? "Connecting…" : "Offline"}</span>
      </div>

      <div className="flex min-h-0 flex-1">
      <ContextMenu>
      <ContextMenuTrigger asChild disabled={readOnly || edit !== null}>
      <div ref={grid} tabIndex={0} onContextMenu={onContextTarget} onKeyDown={onGridKey} onCopy={(e) => copyOut(e, false)} onCut={(e) => copyOut(e, true)} onPaste={onPaste} role="grid" aria-label={`${file.name} spreadsheet`} aria-rowcount={ROWS + 1} aria-colcount={COLS}
        className="min-h-0 min-w-0 flex-1 select-none overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
        <table ref={tableEl} className="table-fixed border-separate border-spacing-0 text-sm" style={{ ...sizeVars, width: TABLE_WIDTH } as React.CSSProperties}>
          <colgroup>
            <col style={{ width: 48 }} />
            {colIdx.map((c) => <col key={c} style={{ width: `var(--col-${columnName(c)}, ${DEFAULT_COL_WIDTH}px)` }} />)}
          </colgroup>
          <thead className="sticky top-0 z-20">
            <tr role="row">
              <th className="sticky left-0 z-30 h-8 w-12 border-b border-r border-border bg-raised" />
              {colIdx.map((c) => {
                const t = typeOf(c); const Icon = ICONS[t];
                return (
                  <th key={c} role="columnheader" data-col-header={c} className="relative h-8 overflow-hidden border-b border-r border-border bg-raised px-2 text-left text-xs font-normal">
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild disabled={readOnly}>
                        <button type="button" className="flex w-full items-center gap-1.5 text-left disabled:cursor-default" aria-label={`Column ${columnName(c)}, ${t}${readOnly ? "" : ". Change type"}`}>
                          <span className="font-mono text-[11px] font-medium text-ink-2">{columnName(c)}</span>
                          {t !== "text" && <Icon className="size-3 text-ink-3" aria-hidden />}
                          {!readOnly && <ChevronDown className="ml-auto size-3 shrink-0 text-ink-3" aria-hidden />}
                        </button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-52">
                        <DropdownMenuRadioGroup value={t} onValueChange={(v) => editSheet(session.doc, () => { if (v === "text") typeMap.delete(columnName(c)); else typeMap.set(columnName(c), v); })}>
                          {COLUMN_TYPES.map((ct) => { const I = ICONS[ct]; return <DropdownMenuRadioItem key={ct} value={ct}><I /> {cap(ct)}</DropdownMenuRadioItem>; })}
                        </DropdownMenuRadioGroup>
                        <DropdownMenuSeparator />
                        {(() => {
                          const [a, b] = isBlock && c >= range.c0 && c <= range.c1 ? [range.c0, range.c1] : [c, c]; const n = b - a + 1;
                          return (
                            <>
                              <DropdownMenuItem onSelect={() => runStructure({ axis: "col", kind: "insert", at: a, count: n })}>Insert {noun(n, "column")} left</DropdownMenuItem>
                              <DropdownMenuItem disabled={b >= COLS - 1} onSelect={() => runStructure({ axis: "col", kind: "insert", at: b + 1, count: n })}>Insert {noun(n, "column")} right</DropdownMenuItem>
                              <DropdownMenuItem variant="destructive" onSelect={() => runStructure({ axis: "col", kind: "delete", at: a, count: n })}>Delete {noun(n, "column")}</DropdownMenuItem>
                            </>
                          );
                        })()}
                      </DropdownMenuContent>
                    </DropdownMenu>
                    {!readOnly && <ResizeHandle kind="col" id={`col-${columnName(c)}`} label={`Resize column ${columnName(c)}`} value={readSize(widthMap.get(columnName(c)), "col")} tabbable={c === anchor.col}
                      onPreview={(px) => previewCol(columnName(c), px)} onCommit={(px) => { if (px !== null) previewCol(columnName(c), px); setColumnWidth(session.doc, columnName(c), px); }} />}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r} role="row" aria-rowindex={r + 2} style={{ height: readSize(heightMap.get(String(r + 1)), "row") }}>
                <th scope="row" data-row-header={r} className="sticky left-0 z-10 w-12 border-b border-r border-border bg-raised text-center font-mono text-[11px] font-normal text-ink-3">{r + 1}
                  {!readOnly && <ResizeHandle kind="row" id={`row-${r + 1}`} label={`Resize row ${r + 1}`} value={readSize(heightMap.get(String(r + 1)), "row")} tabbable={r === anchor.row}
                    onPreview={(px) => previewRow(r, px)} onCommit={(px) => { if (px !== null) previewRow(r, px); setRowHeight(session.doc, r, px); }} />}
                </th>
                {colIdx.map((c) => {
                  const key = cellKey(c, r);
                  const active = anchor.row === r && anchor.col === c;
                  return (
                    <Cell key={c} r={r} c={c} display={engine.display(key)} t={typeOf(c)} api={api} ownColor={ownColor} peer={peerAt(key)}
                      inBlock={inRange(fillPreview ?? range, r, c)} active={active} cut={cutRange !== null && inRange(cutRange, r, c)} handle={!readOnly && r === range.r1 && c === range.c1} editValue={edit && edit.pos.row === r && edit.pos.col === c ? edit.value : null} />
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </ContextMenuTrigger>
      {menu && (
        <ContextMenuContent aria-label="Rows and columns">
          {menu.rows && (() => {
            const [a, b] = menu.rows; const n = b - a + 1;
            return (
              <>
                <ContextMenuItem onSelect={() => runStructure({ axis: "row", kind: "insert", at: a, count: n })}>Insert {noun(n, "row")} above</ContextMenuItem>
                <ContextMenuItem disabled={b >= ROWS - 1} onSelect={() => runStructure({ axis: "row", kind: "insert", at: b + 1, count: n })}>Insert {noun(n, "row")} below</ContextMenuItem>
                <ContextMenuItem variant="destructive" onSelect={() => runStructure({ axis: "row", kind: "delete", at: a, count: n })}>Delete {noun(n, "row")}</ContextMenuItem>
              </>
            );
          })()}
          {menu.rows && menu.cols && <ContextMenuSeparator />}
          {menu.cols && (() => {
            const [a, b] = menu.cols; const n = b - a + 1;
            return (
              <>
                <ContextMenuItem onSelect={() => runStructure({ axis: "col", kind: "insert", at: a, count: n })}>Insert {noun(n, "column")} left</ContextMenuItem>
                <ContextMenuItem disabled={b >= COLS - 1} onSelect={() => runStructure({ axis: "col", kind: "insert", at: b + 1, count: n })}>Insert {noun(n, "column")} right</ContextMenuItem>
                <ContextMenuItem variant="destructive" onSelect={() => runStructure({ axis: "col", kind: "delete", at: a, count: n })}>Delete {noun(n, "column")}</ContextMenuItem>
              </>
            );
          })()}
        </ContextMenuContent>
      )}
      </ContextMenu>
      {chartsOpen && <ChartPanel doc={session.doc} engine={engine} fileId={file.id} readOnly={readOnly} />}
      </div>
    </div>
  );
}

export default function SheetEditor({ file }: { file: FileEntry }) {
  const collab = useCollab(file.id);
  usePageMeta(collab.session ? undefined : { title: file.name, kind: "sheet", peers: [] });
  if (collab.error) return <ErrorState title="This sheet didn't open" error={new Error(collab.error)} onRetry={() => location.reload()} />;
  if (!collab.session) return <div className="animate-pulse p-4" aria-busy="true" aria-label="Opening sheet"><div className="h-8 rounded bg-raised" /><div className="mt-2 space-y-1">{Array.from({ length: 9 }, (_, i) => <div key={i} className="h-8 rounded bg-raised/60" />)}</div></div>;
  return <Surface key={collab.session.fileId} session={collab.session} file={file} synced={collab.synced} status={collab.status} />;
}
