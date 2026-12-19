# Slides editor: design

Status: approved by the project owner in the thread, 2026-12-19. Built so far: phase 1 and the .pptx phase; images are not built. Deviations: none in the model; export skips images. Closes item 17 (and the .pptx part of item 14) in `docs/FEATURE_GAPS.md`.

## Intent
Coedit has Docs, Sheets and a single-user Canvas. Teams also need decks, edited live together, that can be presented and moved to and from PowerPoint.

## Goals (v1)
- New file kind `slides`, created from the file tree like a doc or sheet, with the same roles (viewer read-only, editor edits, non-member 404).
- Live co-editing with remote cursors/selection awareness, through the existing sync sidecar (Yjs over Hocuspocus), exactly like sheets.
- A deck is an ordered list of 16:9 slides. Each slide has a background colour and elements: text box, rectangle, ellipse, line, image (an image already uploaded to the workspace, by blob id).
- Editing: slide sorter on the left (add, duplicate, delete, drag to reorder), stage in the middle (select, drag, resize, edit text inline, delete, z-order), a small inspector on the right (fill, text size, bold/italic, alignment, colour). Undo/redo for own edits (Yjs UndoManager, same pattern as the Sheets undo design).
- Present mode: full screen, arrow keys/click to advance, Esc to exit, works for viewers too.
- Speaker notes per slide (plain text).
- Export to .pptx and import from .pptx, both in the browser. Import reads text boxes, basic shapes and images and drops what it cannot map (charts, SmartArt, animations), and says what it dropped.
- Works on a phone-width screen in view/present mode; editing on touch is best effort (the mobile app is a separate thread).

## Non-goals and anti-goals
- No animations, transitions, charts, tables, SmartArt, master/theme editing in v1.
- No server-side parsing of uploaded .pptx (untrusted zip, so parsed client-side with size and entry-count limits).
- No cross-file embedding of sheets or docs in v1.
- Anti-goal: a deck that opens in PowerPoint with broken text or missing slides.

## Approaches
1. **Yjs document, own React/SVG stage (chosen).** Same sync path, auth, persistence (`doc_states`), tests and ops story as docs and sheets. Concurrent edits to different elements merge cleanly. Cost: we write the stage ourselves (move/resize/text editing), but v1 needs only a small set of shapes.
2. **JSON scene with revisions, like Canvas.** Least new code, but it is last-write-wins on a whole scene, so two people editing different slides can clobber each other. Fails the live co-editing goal.
3. **Embed Excalidraw frames as slides.** Reuses a drawing surface, but gives no slide model, no pptx mapping, no present mode, and Excalidraw is single-user here.

## Data model (Y.Doc)
- `meta`: Y.Map `{ version: 1, width: 1280, height: 720 }`
- `order`: Y.Array<string> of slide ids (reordering is a move in this array)
- `slides`: Y.Map<slideId, Y.Map { bg: string, notes: Y.Text, elements: Y.Map<elId, Y.Map { type, x, y, w, h, rot, z, fill, stroke, text: Y.Text, fontSize, bold, italic, align, color, blobId }> }>
- Element fields are individual keys so two people changing different properties of one element do not conflict. Text is Y.Text so typing merges.
- Limits enforced client side and by the existing sync body/doc size limits: 200 slides, 500 elements per slide.

## Backend
- Alembic `0024_slides_kind.py` (the API-key vault thread also used 0023: whichever merges second renumbers): `ALTER TYPE file_kind ADD VALUE IF NOT EXISTS 'slides'`; downgrade rebuilds the enum without it (same pattern as `0009`). Re-check numbering before committing, as other threads add migrations.
- `routers/files.py`: allow `FileKind.slides` in create; extend `quota.py` wording/state accounting where `doc`/`sheet` are listed; add rows to `MUTATING` in `tests/test_permissions.py` if a route is added (none expected).
- `sync/`: accept the new kind wherever `doc`/`sheet` are accepted (no model-specific logic; the server stores opaque Yjs state).
- Images reuse the existing blob upload/download endpoints and their permission checks; an element stores only the blob id.

## Frontend
- `components/editors/slides/` (stage, sorter, inspector, present mode), `lib/slides.ts` (Y model helpers, pure, unit-tested), `lib/pptx.ts` (export with `pptxgenjs`, import with `jszip` + a small OOXML reader, both unit-tested with fixture files). New dependencies must be MIT/BSD/Apache and pass `make licences`; note them in the README.
- Wire the kind into `file-page.tsx`, `file-tree.tsx`, `palette.tsx`, `nav.ts`, `collab/types.ts`, mocks, and the marketing copy that lists editors.

## Testing
- Unit: model helpers (add/move/delete slide, element ops, undo only own edits, two-client merge), pptx round trip (export then import keeps text, positions within 1%, slide count).
- Backend: create/list/rename/delete a `slides` file with owner/editor/viewer/non-member; migration up/down.
- Sync: two clients converge on a slides doc.
- Browser check with Playwright: create a deck, add slides/text, present mode, export a .pptx and open it with python-pptx to check it parses.

## Phasing
1. Kind plumbing + model + stage with text/shapes + sorter + present (usable deck).
2. Images + notes + undo.
3. .pptx export, then import.
Each phase is one commit series on one branch; I would open a single PR unless you prefer one per phase.

## Left to the builder
Exact inspector layout, snapping/guides, keyboard shortcuts, default fonts (system fonts only, mapped to Calibri/Arial on export).
