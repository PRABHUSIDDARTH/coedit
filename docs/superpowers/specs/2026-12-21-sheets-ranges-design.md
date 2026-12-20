# Sheets: ranges, copy/paste and fill (design)

Status: approved by the owner in conversation (approach A, cut and fill rules as below). Feature-gap rows 8 and 9.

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
- Dates as a fill series (dates are typed text today); fill up/left by drag is allowed but series rules apply downward/rightward only in spirit: see Fill.
- Rewriting formulas elsewhere that point at cut cells (Excel does; we do not).
- Cell formatting, sort, filter, insert/delete rows (separate gap rows 11-13).
- Starting a chart from a selection (small follow-up).

## Anti-goals

- A paste that silently turns formulas into numbers, or shifts a reference off the grid without saying so.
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
- TSV parsing: quotes, embedded tabs/newlines, trailing newline, `\r\n`, a single value, 10,000 rows (bounded), a cell over 10,000 characters (cut like typed input).
- Paste/fill at the grid edge; single-cell clipboard over a selection; selection larger than the clipboard.
- A viewer never writes; copy by a viewer works.
- Copy from the cell editor or formula bar is left to the browser.
- Two peers pasting at once: per-cell last write wins (Yjs map), no crash.
- Performance: a 2600-cell paste is one transaction and one engine batch.

## Left to the builder

File and component names beyond those above, exact styling of the selection and handle, the toast wording, and how the drag handle's pointer capture is wired, provided every goal above holds and the tests listed are written first.
