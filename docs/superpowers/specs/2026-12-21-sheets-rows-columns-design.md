# Sheets: insert, delete and resize rows and columns (design)

Status: draft; owner decisions recorded in the last section, awaiting approval of the whole document. Feature-gap row 11 (the riskiest item in the beta order). The owner chose approach 3 below ("insert by rewrite, kept in one module so it can move to stable ids later").

## Intent and why

A sheet is a fixed 26 x 100 grid: you cannot insert a row, delete a column, widen a column, or fit a longer list. Formatting (row 12) and sorting (row 13) both depend on how a row or column is addressed, so this decides the shape of what comes next. Goal: make a sheet behave like a sheet when you add and remove structure, without losing data or leaving formulas pointing at the wrong cells.

## Goals

1. Insert rows above or below, and columns left or right, as many as the selection spans (a selection of 3 rows inserts 3).
2. Delete the selected rows or columns.
3. Resize a column's width and a row's height by dragging the header edge; double-click resets.
4. A larger grid: rows 100 -> 200 (columns stay A-Z).
5. Everything that points at a cell follows the change: formulas, chart ranges, column types, column widths, row heights.
6. One undo step per operation, covering all of the above.

## Non-goals

- Hide/unhide, freeze panes, whole-row or whole-column selection, drag-to-reorder (rows 12-13).
- More than 26 columns (multi-letter column names touch every reference parser).
- Virtualised rendering for thousands of rows (a separate follow-up if 200 rows proves too slow).
- Fixing slide-chart snapshots: a slide chart is a copy and keeps the range text it was copied with.
- Concurrent-edit correctness across a structural change (see Risks): that is what approach 2 (stable ids) would buy, and is deliberately deferred.

## Anti-goals

- Silent data loss: an insert that pushes content off the grid must be refused, not truncated.
- A formula that silently reads other cells after a structural change, or a reference to a deleted cell that quietly becomes something else.
- An operation that takes more than one undo step, or that undo does not fully restore.
- Column widths or types that stay behind when their column moves.

## Constraints

- Frontend only; no backend, sync or schema change; no new dependency. Cells stay `Y.Map("cells")` keyed `A1`..`Z200`; column types stay `Y.Map("columnTypes")` keyed by letter.
- New synced maps: `colWidths` (letter -> pixels) and `rowHeights` (row number as text -> pixels), both optional (absent = default).
- All writes in one `editSheet`; `createSheetHistory` tracks the two new maps.
- Viewers see the sheet and the sizes but cannot change structure or sizes.
- Builds on `lib/sheet-refs.ts` (the scanner), `lib/sheet-range.ts`, `lib/sheet.ts` (`applyCells`, charts) from the ranges feature.

## Approaches considered

1. **Address keys; an insert or delete rewrites everything in one transaction.** No migration; existing sheets, import and clipboard keep working. Cost: a peer's edit made while someone inserts above it can land one row off.
2. **Stable row and column ids** (the Google Sheets model): an ordered list of ids, cells stored by id; an insert is one array insert and concurrent edits merge correctly. Cost: a new storage format, a migration for every sheet, and changes to formulas, charts, clipboard, import and peer markers; roughly three times the work and the highest risk to what already ships.
3. **(chosen) Approach 1, with the structure code in one module (`lib/sheet-structure.ts`) behind a small interface**, so a later move to ids replaces that module and a migration without touching the editor.

## Design

### The module (`lib/sheet-structure.ts`, pure)
`type StructureOp = { axis: "row" | "col"; kind: "insert" | "delete"; at: number; count: number }` (`at` is a 0-based index; for "insert above row 7" the caller passes `at = 6`; "below" passes `at + 1`).

`planStructure(input, op): StructurePlan | { refused: string }` where `input` holds the sheet's cells (key -> raw), column types, widths, heights and charts, and the plan lists every write and delete (cells, types, widths, heights, chart range edits, chart removals) so the caller applies it inside one `editSheet`. It never touches Yjs itself, so it is tested without a document.

- **Cells move:** insert shifts cells at or beyond `at` by `count`; delete removes the band and shifts the rest up or left. A cell's own text is rewritten the same way as a formula (below).
- **Room check:** an insert is refused (with a message that names how many cells would fall off) when any non-empty cell would move beyond row 200 or column Z. Delete never needs room.
- **Formula rewrite**, extending the scanner in `sheet-refs.ts` (one mapper per reference, so copy-shift, cut-move and structure change share the scanner):
  - Insert: a reference at index >= `at` on the changed axis shifts by `count` (absolute `$` references too: structure is not a copy). A range whose start is before `at` and end at or after `at` grows. A reference before `at` is unchanged.
  - Delete: a reference inside the deleted band becomes `#REF!`; after the band it shifts back by `count`. A range shrinks by the part deleted; a range wholly inside the band becomes `#REF!` (one `#REF!`, as in copy). Whole-column ranges (`A:B`) react to column operations only, whole-row ranges (`1:3`) to row operations only.
  - Strings and text are never touched, as today.
- **Column types, widths** (keyed by letter) and **row heights** (keyed by number) move with their axis; the ones in a deleted band are removed.
- **Charts** (`range` text like `A1:D6`): rewritten with the same range rule. A chart whose entire range is deleted is **removed** (the operation is one undo step, so undo brings it back) and the toast says how many charts went. This is a product call for the owner (alternative: keep it with a broken range, which charts silently wrong).

### Applying it (`lib/sheet.ts`)
`applyStructure(doc, plan)` applies a plan in one `editSheet`. `createSheetHistory(cells, types, charts?, extra?)` also tracks `colWidths` and `rowHeights`.

### Grid size
`ROWS` 100 -> 200. The constant is used by the scanner, clipboard, import and editor, but `parseRange` in `lib/chart.ts` has its own `r >= 100` bound (used by chart read/add/update and the slide-chart source reader) and several texts hard-code "100" (`chart-panel.tsx` "rows 1-100", `importFile.ts`, comments); all of them move to `ROWS`. The reference scanner already accepts row numbers up to 999. The builder measures render time at 200 rows in a real browser; if it is not smooth, the cap is lowered and virtualisation is queued as the follow-up (a ruling, not a stall).

### Editor
- **Menu:** right-click on a cell opens a context menu acting on the current selection: Insert row above / below, Delete row(s), Insert column left / right, Delete column(s). Right-clicking inside a block keeps the block (this also fixes a known annoyance of the ranges work). Column headers' existing dropdown gets the three column items; row headers get a right-click menu with the row items. Items are disabled for viewers. Menu text names the count ("Insert 3 rows above").
- **Selection after:** insert selects the new blank band; delete collapses to the cell now at the start of the band (clamped).
- **Resize:** a drag handle on the right edge of a column header and the bottom edge of a row header; widths 40-600 px, heights 24-400 px (default 120 and 32); double-click resets; sizes sync and are undoable. While dragging, only the local view changes; the change is written on release (one step).
- A pending cut is cancelled by any structural change.
- Rendering uses the stored sizes; the memoised cell stays cheap (sizes are applied on the row and column, not per cell).

## Risks and edge cases the plan must test

- Reference rewrite: every kind of reference (`A1`, `$A$1`, `A1:B2`, `A:B`, `1:3`, lowercase) against insert before, inside and after, and delete before, inside, after and across a range's edge; `#REF!` counts; strings untouched; formulas that are already errors; a 10,000-character formula.
- Insert when content sits at the last row or column (refused, nothing changes); insert when only blank cells would pass the edge (allowed).
- Deleting every row or the whole used area; deleting more than exists (clamped); count larger than the room.
- Undo restores cells, types, widths, heights, charts and chart removals in one step; redo repeats it.
- A viewer cannot open the menu items or drag a handle.
- Two peers inserting at once (merge result is one shift, a known limitation) and a peer typing into a shifted cell (lands at its old address): neither throws, and the engine and grid stay consistent with the shared map.
- A cut pending across an insert is cancelled; the formula engine reloads correctly after thousands of key changes in one transaction.
- CSV import and the clipboard payload follow the new `ROWS`; the clipboard reader's bounds change with it.
- Performance at 200 x 26 (5,200 cells): a structural change and a drag-resize do not freeze the page.

## Left to the builder

File and component names beyond those above, the exact visual of the resize handles and menu, toast wording, how the scanner is parameterised to share code across shift, move and structure (provided the existing `sheet-refs` tests stay green), and the rendering approach for sizes.

## Builder calls added by the review (settled, not owner questions)

- **The scanner needs a whole-range mapper.** `shiftFormula` moves each end of a range alone and returns early at zero offset. Structure changes need a mapper that sees a whole range (grow on insert inside it, shrink across a delete) and that is not short-circuited by a zero offset. The builder adds a second entry point on the same scanner (`rewriteReferences(raw, mapper)` with `mapper` given each single reference and each whole range) and keeps `shiftFormula`'s behaviour and tests unchanged.
- **Range edge rules.** Insert at `at`: a range grows only when `start < at <= end`; an insert exactly at `end + 1` does not grow it (so `SUM(A1:A10)` does not grow when a row goes in below row 10). Reversed ranges (`B5:A1`) are normalised before mapping. A reference pushed beyond row 200 or column Z by an insert becomes `#REF!`. Whole-column/row ranges are removed to one `#REF!` only when their whole band is deleted. Sheet-qualified references (`Sheet1!A1`) are left alone (there is one sheet).
- **Charts.** Only charts `readCharts` returns are rewritten; the 20-chart cap and dropped invalid entries stay as they are.
- **History and re-render.** The two new maps are tracked by `createSheetHistory`, and the editor's store subscribes to them so widths and heights re-render.
- **Sizes need a table-fixed layout.** The table becomes `table-fixed` with a `<colgroup>` driven by the stored widths (defaults 120 px), `min-w-[7.5rem]` and the fixed `minWidth` go; rows take heights from the stored map. A drag updates a CSS variable on the grid, not React state, and writes to the map on release.
- **Right-click.** `Cell.onMouseDown` ignores buttons other than the primary; a right-click on a cell outside the block moves the selection there first, inside the block keeps it.
- **Context menu.** There is no menu component in `components/ui`, but `radix-ui` (already a dependency) includes ContextMenu: add a thin `context-menu.tsx` wrapper, no new dependency. A keyboard path is Shift+F10 / the context-menu key opening the same menu; shortcuts Ctrl+Shift+= (insert) and Ctrl+- (delete) act on the selected rows by default, columns when Alt is held.
- **Resize handles** are `role="separator"` with `aria-orientation`, `aria-valuenow`, focusable, and resize with arrow keys; they sit outside the column header's dropdown button so the button's pointer-down does not swallow them. Row headers become focusable for the menu. Viewers get no handles and no menu items.
- **Insert position.** "Below" and "right" use the selection's last row or column plus one (`r1 + 1`, `c1 + 1`), "above" and "left" its first.
- **Open edit.** An open cell edit is committed before a structural operation. After undo or redo the selection is left where it is.
- **Pending cut** is cancelled explicitly by the operation (`dropCut()`), not only by the key observer.
- **Doc growth.** The builder measures the update size of an insert at row 1 of a full sheet (5,200 keys) and records it; no cap is added now.
- **Menu acts on the selection** (a column header's dropdown acts on that column when the selection does not include it, otherwise on the selection); the band selected after an insert is full width for rows (A-Z) and full height for columns.
- The backend reads sheets only for search text (`backend/app/rag/extract.py`), has no row cap, and is unaffected.

## Owner decisions

- **Concurrency: accepted, and peers are told.** A structural change can race with a peer's concurrent typing and lose that cell's value (Yjs resolves conflicts per cell, so two inserts at different rows also interleave). The design states this plainly; it is not mitigated by blocking. Instead, after an operation the actor's client publishes a short note ("Ranges Check inserted 2 rows above row 7", "... deleted column C") in its awareness state with an incrementing counter; every other open client shows it once as a toast, so a peer can re-check what they were typing. Awareness is ephemeral: a peer who is offline or joins later is not told, and viewers are told too. The module boundary (`lib/sheet-structure.ts`) keeps a later move to stable ids contained.
- **Charts:** the owner did not object to removing a chart whose whole range is deleted (one undo step, counted in the toast); this stays as written unless they say otherwise.

## Changed by the final review

Where this differs from the text above, this is what ships.

- `Sheet1!` is this sheet (the formula engine's name for it), so those references are rewritten. Other sheet names are left alone.
- A reference that already pointed past row 200 moves with a change but does not become `#REF!`.
- The row and column shortcuts use Ctrl only. Cmd+- and Cmd+= stay the browser's zoom.
- A delete by shortcut tells the person who did it, with how to undo.
- The cell editor and viewers keep the browser's own right-click menu.
- The toast other editors see names the person from awareness; the note itself does not carry the name.
