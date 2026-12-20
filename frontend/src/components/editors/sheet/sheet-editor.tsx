"use client";

import { BarChart3, Calendar, ChevronDown, DollarSign, Download, Eye, Hash, Percent, Redo2, Tag, Type, Undo2 } from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useMe } from "@/api/auth";
import { COLUMN_TYPES, type ColumnType } from "@/api/sheetTypes";
import type { FileEntry } from "@/api/workspaces";
import { ErrorState } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { usePageMeta } from "@/hooks/use-page-meta";
import { usePeers } from "@/lib/collab/awareness";
import { useCollab, type CollabSession } from "@/lib/collab/session";
import { rowsToCsv } from "@/lib/csv";
import { downloadText, withExtension } from "@/lib/download";
import { cellKey, columnName, COLS, ROWS, SheetEngine } from "@/lib/formula";
import { takePendingImport } from "@/lib/pendingImport";
import { seatColor, seatForUser } from "@/lib/seats";
import { applyCells, bindSheet, createSheetHistory, editSheet, readCharts, writeCell } from "@/lib/sheet";
import { rangeLabel, rangeOf } from "@/lib/sheet-range";
import { cn } from "@/lib/utils";
import { ChartPanel } from "./chart-panel";
import { alignsRight, formatCell, STATUS_TONE } from "./format";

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
}

/** One grid cell. Memoised: dragging a block re-renders only the cells whose state changed. */
const Cell = memo(function Cell({ r, c, display, t, inBlock, active, editValue, ownColor, peer, api }: {
  r: number; c: number; display: string; t: ColumnType; inBlock: boolean; active: boolean; editValue: string | null; ownColor: string; peer: Peer | undefined; api: React.RefObject<CellApi | null>;
}) {
  const key = cellKey(c, r);
  const shown = formatCell(display, t);
  const err = shown.startsWith("#");
  return (
    <td role="gridcell" aria-selected={inBlock} onMouseDown={(e) => api.current?.down(r, c, e)} onMouseOver={() => api.current?.over(r, c)} onDoubleClick={() => api.current?.dbl(r, c)}
      style={active ? { outline: `2px solid ${ownColor}`, outlineOffset: -2 } : peer ? { outline: `2px solid ${seatColor(peer.seat)}`, outlineOffset: -2 } : undefined}
      className={cn("relative h-8 max-w-0 truncate border-b border-r border-border bg-panel px-2", inBlock && !active && "bg-azure/10", alignsRight(t, shown) && "text-right font-mono text-[13px]", err && "text-danger")}>
      {editValue !== null ? (
        <input autoFocus aria-label={`Edit ${key}`} className={cn("absolute inset-0 z-10 w-full select-text bg-panel px-2 font-mono text-[13px] text-ink outline-none", alignsRight(t, shown) && "text-right")}
          value={editValue} onChange={(e) => api.current?.editChange(e.target.value)} onBlur={() => api.current?.editBlur()} onKeyDown={(e) => api.current?.editKey(e)} />
      ) : t === "status" && shown ? (
        <span className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", TONE[STATUS_TONE[shown] ?? "info"])}>{shown}</span>
      ) : shown}
      {peer && <span className="pointer-events-none absolute -top-px right-0 z-10 -translate-y-full rounded-sm px-1 text-[10px] font-medium leading-4 text-on-fill" style={{ background: seatColor(peer.seat) }}>{peer.name.split(" ")[0]}</span>}
    </td>
  );
});

function Surface({ session, file, synced, status }: { session: CollabSession; file: FileEntry; synced: boolean; status: string }) {
  const me = useMe().data!;
  const peers = usePeers(session.provider);
  const cells = useMemo(() => session.doc.getMap<string>("cells"), [session]);
  const typeMap = useMemo(() => session.doc.getMap<string>("columnTypes"), [session]);
  // No destroy(): React's dev double-mount would leave a destroyed manager that tracks nothing (Undo stayed disabled). It listens only to this doc's maps, which go away with the session.
  const chartList = useMemo(() => session.doc.getArray<unknown>("charts"), [session]);
  const history = useMemo(() => createSheetHistory(cells, typeMap, chartList), [cells, typeMap, chartList]);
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
        typeMap.observe(onType);
        version++; // the initial load happened inside bindSheet
        return () => { unbind(); typeMap.unobserve(onType); };
      },
      get: () => version,
    };
  }, [cells, typeMap, engine]);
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
  const [edit, setEdit] = useState<{ pos: Pos; value: string } | null>(null);
  const grid = useRef<HTMLDivElement>(null);
  const readOnly = session.readOnly;
  const selKey = cellKey(sel.col, sel.row);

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

  const undo = () => { if (!readOnly) history.undo(); };
  const redo = () => { if (!readOnly) history.redo(); };

  const onGridKey = (e: React.KeyboardEvent) => {
    if (edit) return;
    if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
    if (e.ctrlKey && !e.metaKey && !e.shiftKey && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); return; }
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
    else if (e.key === "Escape") { if (isBlock) setHead(anchor); }
    else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey) { e.preventDefault(); setHead(anchor); startEdit(sel, e.key); }
  };
  const api = useRef<CellApi | null>(null);
  useEffect(() => {
    api.current = {
      down: (r, c, e) => {
        if (edit && edit.pos.row === r && edit.pos.col === c) return;
        if (edit) commit();
        if (e.shiftKey) setHead({ row: r, col: c }); else moveTo({ row: r, col: c });
        dragging.current = true;
      },
      over: (r, c) => { if (dragging.current) setHead({ row: r, col: c }); },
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
    const up = () => { dragging.current = false; };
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
      <div ref={grid} tabIndex={0} onKeyDown={onGridKey} role="grid" aria-label={`${file.name} spreadsheet`} aria-rowcount={ROWS + 1} aria-colcount={COLS}
        className="min-h-0 min-w-0 flex-1 select-none overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
        <table className="w-full border-separate border-spacing-0 text-sm" style={{ minWidth: COLS * 120 + 48 }}>
          <thead className="sticky top-0 z-20">
            <tr role="row">
              <th className="sticky left-0 z-30 h-8 w-12 border-b border-r border-border bg-raised" />
              {colIdx.map((c) => {
                const t = typeOf(c); const Icon = ICONS[t];
                return (
                  <th key={c} role="columnheader" className="h-8 min-w-[7.5rem] border-b border-r border-border bg-raised px-2 text-left text-xs font-normal">
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild disabled={readOnly}>
                        <button type="button" className="flex w-full items-center gap-1.5 text-left disabled:cursor-default" aria-label={`Column ${columnName(c)}, ${t}${readOnly ? "" : ". Change type"}`}>
                          <span className="font-mono text-[11px] font-medium text-ink-2">{columnName(c)}</span>
                          {t !== "text" && <Icon className="size-3 text-ink-3" aria-hidden />}
                          {!readOnly && <ChevronDown className="ml-auto size-3 shrink-0 text-ink-3" aria-hidden />}
                        </button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-40">
                        <DropdownMenuRadioGroup value={t} onValueChange={(v) => editSheet(session.doc, () => { if (v === "text") typeMap.delete(columnName(c)); else typeMap.set(columnName(c), v); })}>
                          {COLUMN_TYPES.map((ct) => { const I = ICONS[ct]; return <DropdownMenuRadioItem key={ct} value={ct}><I /> {cap(ct)}</DropdownMenuRadioItem>; })}
                        </DropdownMenuRadioGroup>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r} role="row" aria-rowindex={r + 2}>
                <th scope="row" className="sticky left-0 z-10 h-8 w-12 border-b border-r border-border bg-raised text-center font-mono text-[11px] font-normal text-ink-3">{r + 1}</th>
                {colIdx.map((c) => {
                  const key = cellKey(c, r);
                  const active = anchor.row === r && anchor.col === c;
                  return (
                    <Cell key={c} r={r} c={c} display={engine.display(key)} t={typeOf(c)} api={api} ownColor={ownColor} peer={peerAt(key)}
                      inBlock={r >= range.r0 && r <= range.r1 && c >= range.c0 && c <= range.c1} active={active} editValue={edit && edit.pos.row === r && edit.pos.col === c ? edit.value : null} />
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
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
