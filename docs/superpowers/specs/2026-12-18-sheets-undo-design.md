# Sheets undo and redo: design

Status: approved by the project owner in the thread, 2026-12-18. Closes item 10 in `docs/FEATURE_GAPS.md`.

## Intent
Edits to a shared sheet should be reversible without risk to collaborators' work.

## Goals
- Cmd/Ctrl+Z undoes and Cmd/Ctrl+Shift+Z or Ctrl+Y redoes, when the grid has focus.
- Undo reverses only this client's own changes, never a collaborator's.
- One step per committed cell edit, per Delete or Backspace on a cell, and per column-type change.
- Undo and Redo buttons in the toolbar, disabled when there is nothing to do.

## Non-goals and anti-goals
- No server-side or shared history (that is version history, item 6).
- The CSV import is not undoable, so one keystroke cannot empty a freshly imported sheet.
- Nothing happens in view-only mode.
- While typing in a cell or the formula bar, the browser's own text undo applies.

## Approaches
1. Yjs `UndoManager` over `cells` and `columnTypes`, tracking only an explicit local origin (chosen).
2. A hand-rolled undo stack: breaks under concurrent edits.
3. Server-side history: much larger, a separate roadmap item.

## Decisions
- Local edits run in a transaction with a dedicated origin (`LOCAL_EDIT`); only that origin is tracked. Remote updates and the import use other origins.
- If a collaborator changed the same cell after you, undo restores your earlier value over theirs (standard Yjs behavior).
- History is per open session and is not kept across reloads.
