# Feature gaps: Docs, Sheets and Slides

A short, prioritised list, not full parity. Written 2026-11-29 against commit `09fd8e4`.

**How to read it**

- **Which features and in what order is a judgment call.** Official help pages show that a feature exists in Google's or Microsoft's tools. They do not say how many people use it, and no user research was done. Office names in the second column that no linked page covers come from general knowledge.
- **Coedit status** comes from reading the code in this repository (and the installed TipTap and HyperFormula packages), not from clicking through the app.
  **Has** = usable today. **Partial** = some of it. **Missing** = no control or behaviour found.
- **Effort** is a rough, untested guess for one developer, with tests: **S** about 1–3 days, **M** about 1–2 weeks, **L** 3 weeks or more.

## The list

| # | Feature | Office equivalent | Coedit today | Effort and why | Group |
|---|---|---|---|---|---|
| 1 | **Edit together live** (Docs, Sheets, Slides) | co-authoring in Word, Excel, PowerPoint | **Has** for docs and sheets, with others' cursors. The canvas is single-user | none for docs and sheets | already there |
| 2 | **Text formatting and links** (Docs) | Word | **Partial.** Buttons: bold, italic, strikethrough, inline code, headings 1–3, lists, quote, code block. Underline only by Ctrl+U; typed or pasted web addresses become links, with no way to add or edit one. No alignment, fonts, sizes, colours or highlight | **M**: underline and link buttons are S; the rest needs new editor extensions, and export must keep them | beta |
| 3 | **Tables** (Docs) | Word | **Partial.** Inserts a 3×3 table; no control to add, delete, merge or resize rows and columns | **S**: the table extension has the commands; resizing and a menu are the work | beta |
| 4 | **Find and replace** (Docs, Sheets) | Word, Excel | **Missing.** Only the browser's own Find, which cannot replace | **S** for docs, **S** for sheets | beta |
| 5 | **Comments with reply and resolve** | Word, Excel comments | **Partial.** Select text and add a comment. No reply, resolve or delete; the list is hidden on windows narrower than 1280 px | **M**: threads, states, permissions and a phone layout | beta |
| 6 | **Version history and restore** (Docs, Sheets) | Version history | **Missing** for docs and sheets (only uploaded files keep versions). Docs have undo in the open editor | **L**: snapshots, storage limits, preview, and a restore that is safe while others edit | beta |
| 7 | **Formulas** (Sheets) | Excel formulas | **Has** calculation (HyperFormula) when typed. No suggestions while typing and no clicking cells into a formula | **M** for the typing help | calculation already there; help is later |
| 8 | **Select a range; copy, cut and paste** (Sheets) | Excel | **Shipped, with limits**: drag, shift+click or shift+arrows select one rectangle (label like `B2:D6`); Delete clears it; copy, cut and paste keep formulas and shift their references (a reference pushed off the grid becomes `#REF!`, with a toast); tab-separated text goes to and from Excel and Google Sheets; each operation is one undo step | Missing: several separate ranges, whole row or column selection, rewriting formulas elsewhere when cells are cut (Excel does), chart from a selection | beta |
| 9 | **Drag to fill values, series and formulas** (Sheets) | Excel fill handle | **Shipped, with limits**: a corner handle (mouse) and Ctrl+D / Ctrl+R; numbers continue as a series, text like `Q1` or `Item 7` steps, formulas shift their references, anything else repeats; up and left work too | Dates and times repeat. Missing: dates as a series, auto-scroll while dragging past the edge, a keyboard route for the handle | beta |
| 10 | **Undo and redo** (Sheets) | Excel | **Done** on the branch `claude/project-thread-84k6xl` (not yet merged): Ctrl/Cmd+Z, redo, toolbar buttons, own edits only | **S**: an undo manager on the shared cells that undoes only your own changes | beta, do first |
| 11 | **Insert, delete and resize rows and columns; bigger grid** (Sheets) | Excel | **Missing.** Fixed at 26 columns × 100 rows; a larger CSV is cut off | **L, highest risk**: cells are stored by address (such as `B7`), so inserting a row must move cells and formula references while others edit. **Design this before building** | beta |
| 12 | **Cell and number formatting** (Sheets) | Excel | **Partial.** One type per column (text, number, currency in USD, percent, date, status). No bold, colour, alignment, per-cell format or decimal places | **M** | beta |
| 13 | **Sort, filter and freeze** (Sheets) | Excel | **Missing.** Only the letter row and number column stay in view | **M**: sorting rewrites shared cells; filtering should be per person | beta |
| 14 | **Open and save Office files and PDF** | .docx, .xlsx, .pptx | **Partial.** Imports `.md` and `.csv` (2 MB); exports `.md` from docs, `.csv` from sheets, PNG or SVG from the canvas. `.pptx` for slides (branch above); no .docx or .xlsx and no print layout | **L**: new libraries (note them in the README), fidelity testing, safe parsing of uploads | later |
| 15 | **Images in documents** | Word pictures | **Missing** | **M**: upload, permissions, size limits, export | later |
| 16 | **Charts** (Sheets and Slides) | Excel charts | **Shipped, with limits**: bar, line, area (stacked too) and pie, drawn from one typed range (`A1:D6`) in a Sheets Charts panel, live from the computed cells; a chart element in Slides with its own data table; a snapshot link (Copy for slides, then Update from sheet); native .pptx export (import still drops charts) | Missing: more kinds (scatter, combo, secondary axis), several ranges, charts inside .xlsx or PDF export, images of charts, a live link that follows the sheet | later |
| 17 | **Slide decks with a present mode** | PowerPoint | **Partial** (branch `claude/project-thread-h8av02`, see `docs/superpowers/specs/2026-12-19-slides-editor-design.md`): live co-editing, text/shape/line elements, speaker notes, own-edit undo, present mode, .pptx export and import. Slides v2 (`docs/superpowers/specs/2026-12-20-slides-v2-design.md`) has added themes, layouts and templates (phase 1) and multi-select, groups, copy/paste, align and snap, more shapes and arrows, and others' selections (phase 2), and rich text (phase 3: bold, italic, underline, colour, highlight, size, alignment, lists, links, live carets, round-tripped through .pptx). Tables and image crop (phase 4; round-tripped through .pptx, with crop on export only). Transitions, entrance animations and a presenter view with an audience window (phase 5; not exported to .pptx, and the export says so). Comments on a slide or element with replies and resolve (phase 6; not exported to .pptx). Charts shipped (row 16). | **M** for images, then tables | later |

## Grouped

### Needed for a public beta

In a suggested build order:

1. **Sheets basics:** undo (10), range with copy and paste (8) and drag to fill (9): all three done.
2. **Rows and columns (11):** write the design first; it decides how cells are stored, which formatting and sorting depend on.
3. **Sheets everyday use:** formatting (12), sort, filter and freeze (13).
4. **Docs basics:** tables (3), text formatting and links (2), find and replace (4).
5. **Working safely together:** comments (5), version history (6).

Rough size of these 11 items: three S (3, 4, 10), six M (2, 5, 8, 9, 12, 13) and two L (6, 11). Added up, the guesses come to **about three to five months or more** for one developer.

Two calls you may want to change:

- **Version history is in the beta** because other people can overwrite work, and a sheet has no way back at all today. It is also one of the two large items.
- **Office file import and export is not.** Move it up if your testers will arrive with Excel and Word files; it is then probably the first thing they try.

### Nice later

- From the table: formula typing help (7), Office files and PDF (14), images (15), slide decks (17).
- Not in the table, all missing unless noted: multiple sheet tabs (**L**; the engine can hold several, the app uses one); drop-down lists and data validation (**M**); conditional formatting (**M**; only status values are coloured today); suggest-edits mode (**L**); speaker notes (after slide decks).

### Skip for now

- Pivot tables.
- Slide themes, a theme builder, transitions and animations.
- Full feature parity with either suite.

## Official help pages

Found by search and checked to load on 2026-11-29. The list relies on the pages' titles and search summaries; not every page was read in full.

| Topic | Pages |
|---|---|
| Sheets shortcuts (copy, paste, undo, fill) | [Google](https://support.google.com/docs/answer/181110) |
| Fill and copying formulas | [Excel: fill](https://support.microsoft.com/en-us/office/fill-data-automatically-in-worksheet-cells-74e31bdd-d993-45da-aa82-35a236c5b5db) · [Excel: copy a formula](https://support.microsoft.com/en-us/excel/move-or-copy-a-formula-in-excel) |
| Sort, filter, freeze, rows and columns | [Google: sort and filter](https://support.google.com/docs/answer/3540681) · [Google: freeze and merge](https://support.google.com/docs/answer/9060449) |
| Sheet tabs | [Excel](https://support.microsoft.com/en-us/office/insert-or-delete-a-worksheet-19d3d21e-a3b3-4e13-a422-d1f43f1faaf2) |
| Conditional formatting, validation | [Google](https://support.google.com/docs/answer/78413) · [Excel](https://support.microsoft.com/en-us/excel/get-started/apply-data-validation-to-cells) |
| Charts, pivot tables | [Google: charts](https://support.google.com/docs/answer/63824) · [Google: pivot tables](https://support.google.com/docs/answer/1272900) |
| Docs formatting, images, links | [paragraphs and fonts](https://support.google.com/docs/answer/1663349) · [images](https://support.google.com/docs/answer/97447) · [links](https://support.google.com/docs/answer/45893) |
| Find and replace | [Google](https://support.google.com/docs/answer/62754) |
| Comments, suggestions, versions | [comments](https://support.google.com/docs/answer/65129) · [suggest edits](https://support.google.com/docs/answer/6033474) · [file versions](https://support.google.com/drive/answer/2409045) |
| Print, download, Office formats | [print](https://support.google.com/docs/answer/143346) · [download](https://support.google.com/docs/answer/49114) · [export spreadsheets](https://support.google.com/docs/answer/9330963) · [from PowerPoint](https://support.google.com/docs/answer/9310378) |
| Slides | [basics](https://support.google.com/docs/answer/2763168) · [themes and layouts](https://support.google.com/docs/answer/1705254) · [presenting](https://support.google.com/docs/answer/1696787) |

No official page was found in these searches for table editing in documents; its place in the list is judgment alone.

## Status: rows and columns (item 11) — built on `feat/sheets-rows-cols`, not yet merged
Insert and delete rows and columns (context menu, column header menu, Ctrl+Shift+= / Ctrl+-, Alt for columns), drag and keyboard resize, a 26 x 200 grid; formulas, chart ranges, column types, widths and heights follow in one undo step; other editors get a toast. Limits: columns stay A-Z, no virtualisation, a concurrent edit can race a structural change, slide-chart snapshots keep their range, no hide/freeze. The final whole-branch review has not been run yet.
