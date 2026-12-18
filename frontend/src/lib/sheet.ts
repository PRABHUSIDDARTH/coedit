import * as Y from "yjs";
import type { SheetEngine } from "./formula";

/** Transaction origin of this client's own edits. Only this origin is undoable. */
export const LOCAL_EDIT = Symbol("sheet-local-edit");

/** Run `fn` as one local, undoable change. Inside an outer transaction (such as the import) the outer origin wins. */
export function editSheet(doc: Y.Doc, fn: () => void): void {
  doc.transact(fn, LOCAL_EDIT);
}

/** Undo and redo for this client's edits to the cells and column types; collaborators' changes are never touched. */
export function createSheetHistory(cells: Y.Map<string>, types: Y.Map<string>): Y.UndoManager {
  return new Y.UndoManager([cells, types], { trackedOrigins: new Set([LOCAL_EDIT]), captureTimeout: 0 });
}

/** Write one cell's raw input to the shared map; empty input removes the key. */
export function writeCell(cells: Y.Map<string>, key: string, raw: string): void {
  const apply = () => {
    if (raw.trim() === "") {
      if (cells.has(key)) cells.delete(key);
    } else if (cells.get(key) !== raw) {
      cells.set(key, raw);
    }
  };
  if (cells.doc) editSheet(cells.doc, apply);
  else apply();
}

/**
 * Keep a formula engine in step with the shared `cells` map: load what is there, then apply
 * every local or remote change. `onChange` fires after each batch. Returns an unbind function.
 */
export function bindSheet(cells: Y.Map<string>, engine: SheetEngine, onChange: () => void): () => void {
  engine.load(cells.entries());
  const observer = (event: Y.YMapEvent<string>) => {
    engine.load([...event.keysChanged].map((key) => [key, cells.get(key)] as const));
    onChange();
  };
  cells.observe(observer);
  return () => cells.unobserve(observer);
}
