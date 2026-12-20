# Sheets: ranges, copy/paste and fill (design)

Status: approved by the owner in conversation (approach A, cut and fill rules as below); builder calls from the review are in the last section. Feature-gap rows 8 and 9.

## Intent and why

Today the grid has one active cell (`sel` in `sheet-editor.tsx`). You cannot select a block, copy a column, paste from Excel or drag to fill. This is the biggest daily-use gap in Sheets and the first item in the beta build order (`docs/FEATURE_GAPS.md`).

## Goals

1. Select a rectangle of cells (drag, shift+click, shift+arrows) and see it.
2. Copy, cut and paste blocks inside Coedit with formulas kept and relative references shifted.
3. Copy out to, and paste in from, Excel/Sheets/CSV as tab-separated text.
4. Fill: drag the selection's corner handle, or Ctrl+D (down) / Ctrl+R (right), with series for numbers and `Q1`-style text.
5. Delete/Backspace clears the whole selection.
6. Every paste, fill, cut and clear is one undo step (own edits only, as today).

## Non-goals

- Several separate ranges at once; selecting whole rows or columns (no row/column headers actions yet).
- Dates as a fill series (dates are typed text today).
- Rewriting formulas elsewhere that point at cut cells (Excel does; we do not).
- Cell formatting, sort, filter, insert/delete rows (separate gap rows 11-13).
- Starting a chart from a selection (small follow-up).

## Anti-goals

- A paste that silently turns formulas into numbers, or shifts a reference off the grid without saying so (a toast counts the `#REF!` results as well as the dropped cells).
- A paste or fill that a viewer can perform, or that writes outside 26 x 100.
- Hostile clipboard text making the editor slow or throw.

## Constraints

- Cells live as raw strings in `Y.Map("cells")` keyed `A1`..`Z100`; `SheetEngine` only evaluates them (`lib/formula.ts`). All writes go through `editSheet` so undo tracks them. Stay inside `COLS = 26`, `ROWS = 100`.
- Frontend only: no backend, sync or schema change, no new dependency.
- Clipboard custom types work only inside a real copy event (same lesson as the slides chart copy, `lib/slide-clipboard.ts`).

## Approaches considered

- **A. Own reference shifter (chosen).** A pure function `shiftFormula(formula, dRow, dCol)` moving A1 references, honouring `$`, ranges and string literals, giving `#REF!` for a reference pushed off the grid. Small, testable, reusable by the later insert/delete-rows work. Checked against HyperFormula's own paste as an oracle in tests.
- B. Run copy/paste through a scratch HyperFormula and read formulas back. Inherits engine rules exactly, but heavier, and its off-grid behaviour is not ours.
- C. Paste values only. Cheapest, loses formulas; rejected.

## Design

### Selection (`lib/sheet-range.ts`, pure)
`type Range = {c0, r0, c1, r1}` always normalised (c0<=c1, r0<=r1). Helpers: `normalise`, `contains`, `clampToGrid`, `rangeLabel`("B2:D6"). The editor keeps `anchor` and `head` (`Pos`); the active cell is the anchor; the selection is the normalised rectangle. Mouse down sets both, drag moves head, shift+click and shift+arrows move head. Plain arrows/Tab collapse to one cell as today. The status box shows `B2:D6` for a block. Selected cells get a tinted background and an outline; the active cell keeps its current outline. Peers' cell markers are unchanged.

### Reference shifting (`lib/sheet-refs.ts`, pure)
`shiftFormula(raw: string, dRow: number, dCol: number): string`: non-formula text is returned unchanged. Inside a formula, tokens inside double quotes are skipped; `[$]COL[$]ROW` references (and `A1:B2` ranges, each end shifted on its own) move by the offset unless the part is absolute (`$`). A result outside A1..Z100 turns that reference into `#REF!`, as Excel does. Function names that look like references (`LOG10`) are not references: a reference must not be followed by `(` or preceded by a letter, digit, `_` or `.`.

### Copy, cut, paste (`lib/sheet-clipboard.ts`, pure + the copy/paste handlers)
- Block model: `{ origin: {c0,r0}, rows: string[][] }` of raw inputs.
- **Copy** (real `copy` event on the grid, also the toolbar-free Ctrl/Cmd+C): writes `text/plain` TSV of computed display values (what Excel shows) and the custom type `application/x-coedit-sheet+json` with the raw block and origin. Skips when the focus is in an input (cell editor, formula bar). Size cap on what is written: the grid itself (2600 cells).
- **Cut** = copy, then clear the source in one `editSheet`; references elsewhere are not rewritten.
- **Paste** (`paste` event): if the custom type parses (strict allowlist reader, bounded size and shape, never throws) and its origin is known, shift each formula by `(dest - origin)` and write; otherwise parse `text/plain` as TSV (rows on `\n`/`\r\n`, cells on tab, quoted fields with embedded tabs/newlines per CSV rules, bounded to 100 rows x 26 columns before use). A single-cell clipboard pasted onto a larger selection repeats to fill it. The block lands with its top-left at the selection's top-left. Cells beyond column Z or row 100 are dropped and a toast says how many. Pasted text keeps exactly what the cell would hold if typed; values from Excel that start with `=` are formulas, as if typed.
- **Delete/Backspace** clear every cell in the selection (one step). Viewers: select and copy only; paste, cut, fill and clear do nothing.

### Fill (`lib/sheet-fill.ts`, pure + the drag handle)
`fillRange(source: string[][], target: Range, direction): string[][]` returns the raw inputs for the target cells.
- Source cells are taken per row (fill right/left) or per column (fill down/up).
- All source cells numeric and 2+ of them: continue the linear series by the step between the last two. One numeric cell: repeat it.
- Text ending in a number (`Q1`, `Item 7`, `A-9`) and 2+ cells with the same prefix and a consistent step: continue the series; one such cell steps by +1 (this is the one place we differ from "one value repeats", matching what people expect from `Q1`).
- Formulas: each filled cell is the source formula shifted by its distance (`shiftFormula`), cycling through source cells.
- Anything else: repeat the source cells in a cycle.
- Fill up/left continue the series backwards (negative steps).
- UI: a small handle at the selection's bottom-right corner (editors only); dragging it extends the selection along one axis (the larger movement) and fills on release. Ctrl+D fills down from the top row of the selection, Ctrl+R fills right from the left column. Dragging beyond the grid clamps to it.

### Undo
Each operation is one `editSheet` transaction, so `createSheetHistory` (cells, columnTypes, charts) undoes it as one step. After undo/redo the selection stays.

### Charts
No change. The Charts panel keeps its typed range. (Chart from selection is a later, small addition.)

## Risks and edge cases the plan must test

- `shiftFormula`: `$` combinations, ranges, `SUM(B2:B5)`, strings containing `A1`, `LOG10(A1)`, shifting to row 0/column -1 or past Z/100 (`#REF!`), formulas that are already errors, very long text.
- TSV parsing: quotes, embedded tabs/newlines, trailing newline, `\r\n`, a single value, 10,000 rows (bounded), a cell over 10,000 characters (cut to 10,000; typing gets the same cap).
- Paste/fill at the grid edge; single-cell clipboard over a selection; selection larger than the clipboard.
- A viewer never writes; copy by a viewer works.
- Copy from the cell editor or formula bar is left to the browser.
- Two peers pasting at once: per-cell last write wins (Yjs map), no crash.
- Performance: a 2600-cell paste is one transaction and one engine batch.

## Left to the builder

File and component names beyond those above, exact styling of the selection and handle, the toast wording, and how the drag handle's pointer capture is wired, provided every goal above holds and the tests listed are written first.

## Builder calls added by the review (settled, not owner questions)

- **Shapes.** Reuse `Range` and `parseRange` from `lib/chart.ts` ({c0,r0,c1,r1}); the editor's `Pos` {row,col} converts at the edge. `lib/sheet-range.ts` adds only what is missing (`normalise`, `contains`, `clampToGrid`, `rangeLabel`). `fillRange(source: string[][], count: number, direction: "down"|"up"|"right"|"left"): string[][]` returns only the new cells (target without the source). The status box widens to fit `A100:Z100`.
- **Cut** keeps the source in place and marks it (dashed outline); the source is cleared when the paste lands, in the same transaction, and only if the clipboard still holds our own cut (same session, same origin). A failed clipboard write loses nothing. Escape clears the mark. References elsewhere are not rewritten.
- **Ctrl+D / Ctrl+R** with one cell selected copy from the cell above / to the left (Excel); with a block they fill from its first row / column. `ctrlKey` only (not `altKey`); Cmd+D on Mac is accepted, Cmd+R is not taken (it reloads). Both call `preventDefault`.
- **Clipboard text** is `engine.display` values (plain, so a round trip through CSV stays numeric). Copy-out quotes TSV cells containing tab, newline or quote. Paste-in parses TSV with Papa and an explicit `\t` delimiter (never `parseCsv`, which guesses a comma). "Origin not known" means the custom type is missing, malformed, or from a different file id (a block copied from another sheet still pastes, with references shifted by the same offset).
- **Tiling.** A clipboard block smaller than the selection repeats to fill it when the selection is an exact multiple of it in both directions; otherwise it pastes once at the selection's top-left.
- **References.** Tokens are `[A-Za-z]+` then digits, case-insensitive, checked against the grid after shifting (`=a1` shifts; `AA1` is off-grid and left as `#REF!` source text only if it would be shifted). A range whose either end leaves the grid becomes a single `#REF!` (not `#REF!:B5`). Column ranges (`A:B`) and row ranges (`1:3`) are shifted as whole-axis references. The HyperFormula oracle test (`hf.copy` then `hf.paste`, formulas read with `getCellFormula`) is used only for in-grid cases.
- **Fill numbers.** "Numeric" means the raw text matches `NUMBER` (`formula.ts`); formulas never take part in a series (they shift). Values are start + i*step, rounded to 10 significant digits before writing, so 0.1, 0.2 continues 0.3. For text ending in a number the number keeps its width (`Q01` continues `Q02`) and a leading `-` is part of the prefix (`A-9` is prefix `A-`, number 9); decimals are not a series (`v1.5` repeats).
- **Fill handle.** Dragging back inside the selection does nothing until it leaves it again; the handle is mouse only, Ctrl+D/R are the keyboard route. Auto-scroll while dragging past the grid edge is out of scope (the drag clamps to the visible edge cell).
- **Keys.** Typing, Enter or F2 with a block selected edit the anchor cell and collapse the selection to it; Escape collapses a block to its anchor; Delete/Backspace clear the whole block in one `editSheet`. Shift+click extends; Shift+Tab keeps moving left.
- **Focus and selection.** The grid gets `select-none` while dragging (no preventDefault on mousedown, so it keeps focus). The cell editor's input and the formula bar get an `inField` guard so copy/paste/Ctrl+D inside them stay with the browser. Mouse-up outside the grid ends the drag (a window listener). Only the active cell is shown to peers; the block is local. Cells in a block get `aria-selected`.
- **Performance.** During a drag only the selection state changes; cell rendering is memoised per cell so a mouse move does not re-run `formatCell` for all 2600 cells.
- **Writes.** The operations call `cells.set`/`delete` directly inside one `editSheet` (the CSV import's bare `doc.transact` is an existing exception). Concurrent writes to a cell are resolved by Yjs (client order), not "last write wins"; a cut can overwrite a value a peer typed, as any edit can.
- **Browsers.** Copy/paste events are handled on the grid element (focusable, `tabIndex=0`). The slides clipboard pattern was only driven in Chromium; the plan must say Firefox and Safari were not checked unless they are.

## Changes after the final review (owner approved: "fix all three")

- **A cut moves, it does not copy.** Pasting a cut block keeps each formula pointing where it pointed; a reference to a cell inside the cut block follows the block (`$` included); a range follows only when both ends are inside; whole-column and whole-row ranges stay. Formulas elsewhere that point at the cut cells are still not rewritten. A moved block is not tiled over a larger selection. This replaces "references shifted like a copy" for cut.
- **A pending cut is cancelled by any write into its source**, local or from a peer, so the old value can never overwrite a later edit.
- **Fill repeats dates and times** (`2026-01-30`, `10:30`, `12/05/2026`) instead of stepping their last part; a number that ends a longer numeric token is not a series. Real date series are still out of scope.
