# Slides v2, phase 6 (Comments) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** People can comment on a slide or on one element of it, reply, resolve and delete, in a Comments panel in the slides editor, and a slide's thumbnail shows how many open comments it has.

**Architecture:** Comments live in the deck's Y.Doc as a new top-level `comments` array (so they sync and persist with the deck, like Docs). One pure module owns the storage, the allowlisted reader and the writers; a hook subscribes to it; a presentational panel renders it; the editor wires the two together. Comments are outside the undo history on purpose (Ctrl+Z never removes someone's comment). No backend or sync change.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, vitest (`react-dom/server` and jsdom as in phases 1 to 5). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-20-slides-v2-design.md` (goal C17; data model row `comments`; "Comments: same rule as Docs"; ".pptx": comments are not exported and a toast lists them).

## Global Constraints

- Additive: a deck without a `comments` key opens, renders, exports, edits and presents exactly as before; nothing writes `comments` until someone comments. Comments are never drawn on the stage, in Present, the presenter view or the audience window.
- Stored shape (spec): `comments` is a `Y.Array` whose entries read as `{ id, slideId, elementId?, author, authorId, text, at, resolved, replies: [{ id, author, authorId, text, at }] }`. Builder's call: each entry is stored as a `Y.Map` with `replies` a `Y.Array` of plain reply objects, so two people replying (or one replying while another resolves) never overwrite each other; `toJSON()` still gives the spec shape.
- Caps: `MAX_COMMENTS = 500`, `MAX_REPLIES = 200` per comment, `MAX_COMMENT_TEXT = 4000` characters. Writers refuse past a cap (return `null`); the reader shows at most the first 500 comments and 200 replies and truncates text, whatever a peer wrote.
- Permissions (spec): editors and owners add, reply and resolve; any editor may delete a comment or a reply; viewers read only. The sync server already refuses viewer writes (`connectionConfig.readOnly`); the UI also hides every write control for a viewer. `author` and `authorId` are written by the client, as in Docs; this gives no extra power because deletion is open to every editor.
- Text is data: comments and replies render as text, never as HTML.
- Comments are not in the undo history (`createDeckHistory` tracks `order`, `slides`, `meta` only; comment writes use their own origin `COMMENT_ORIGIN`). Duplicating a slide, copy/paste and templates do not copy comments. A comment whose slide no longer exists is neither listed nor counted (it comes back if undo restores the slide); one whose element is gone reads as a slide-level comment.
- Not exported to .pptx; the export toast names "comments" when the deck has any visible comment. `make test` and `make lint` green; one commit per task; `frontend/` only.

## Review Focus

1. Hostile `comments` entries from a peer writing the Y.Doc directly (an entry that is not a Y.Map or object, `replies` not an array, `resolved` a string, duplicate ids, `__proto__` keys, 10 MB text, thousands of entries or replies, a `<script>` string): the reader returns bounded, valid values or drops the entry; the panel renders text only (Tasks 1, 2).
2. A comment on a slide or element that has since been deleted (and a slide restored by undo): not listed or counted when the slide is gone, slide-level when only the element is gone; a composer aimed at an element a peer just deleted attaches to the slide instead of a dead id (Tasks 1, 3).
3. Concurrent edits: two editors replying at once keep both replies; resolve and reply together keep both; a reply or resolve on a comment deleted meanwhile is a quiet no-op (Task 1).
4. The 500-comment cap: the composer says so and is disabled, writers return `null`, and a peer pushing past it does not break readers (Tasks 1, 2).
5. Keys: typing in the composer or a reply box (Delete, Backspace, Ctrl+Z, Ctrl+D) never edits the deck or undoes anything; Ctrl+Z in the editor never removes or restores a comment; a viewer sees the list with no write controls (Tasks 1, 3).

---

### Task 1: Comment model

**Files:**
- Create: `frontend/src/lib/slide-comments.ts`, `frontend/src/lib/slide-comments.test.ts`

**Interfaces:**
- Consumes: `slideIds(doc)`, `readSlide(doc, id)` from `lib/slides.ts` (to check a target exists), `createDeckHistory`.
- Produces (all exported from `lib/slide-comments.ts`):
  - `MAX_COMMENTS`, `MAX_REPLIES`, `MAX_COMMENT_TEXT`, `COMMENT_ORIGIN: unique symbol`
  - `interface CommentReply { id: string; author: string; authorId: string; text: string; at: string }`
  - `interface DeckComment extends CommentReply { slideId: string; elementId?: string; resolved: boolean; replies: CommentReply[] }`
  - `interface CommentAuthor { id: string; name: string }`
  - `readComments(doc: Y.Doc): DeckComment[]` (document order; allowlisted; capped)
  - `addComment(doc, who: CommentAuthor, target: { slideId: string; elementId?: string }, text: string): string | null`
  - `addReply(doc, who, commentId: string, text: string): string | null`
  - `setResolved(doc, commentId: string, resolved: boolean): void`, `deleteComment(doc, commentId: string): void`, `deleteReply(doc, commentId: string, replyId: string): void`
  - `visibleComments(all: DeckComment[], slideIds: string[]): DeckComment[]` (only those on a slide in `slideIds`)
  - `openCounts(all: DeckComment[], slideIds: string[]): Map<string, number>` (unresolved comments per slide id)

- [ ] **Step 1: Write the failing tests** in `slide-comments.test.ts` (a deck from `ensureDeck`, plus `addElement` for an element target). Names and assertions:
  - `adds a slide comment and reads it back`: `readComments` equals `[{ id, slideId, author: "Ada", authorId: "u1", text: "Hi", at: <ISO string>, resolved: false, replies: [] }]` with no `elementId` key; `addComment` with an element target on that slide keeps `elementId`.
  - `refuses blank text, a missing slide, an element not on that slide`: each returns `null` and writes nothing. Text is trimmed and cut to `MAX_COMMENT_TEXT`.
  - `replies keep order and refuse past MAX_REPLIES or on a missing comment`.
  - `resolve, reopen and delete are no-ops on a missing id` (no throw); `deleteReply` removes only that reply.
  - `two peers replying at once keep both; resolve and reply together keep both` (two Y.Docs synced with `Y.applyUpdate` both ways after concurrent edits).
  - `comments are not in the undo history`: add a comment, then an element edit; `history.undo()` undoes the element edit and the comment stays; `history.redo()` does not duplicate it.
  - `addComment refuses at MAX_COMMENTS` (fill through the Y.Array directly).
  - `hostile entries`: write straight into `doc.getArray("comments")` a number, `null`, a string, a plain object with `replies: "x"`, `resolved: "yes"`, text of 10 000 characters, a `__proto__` key, an id repeated, 600 entries, a comment with 300 replies; `readComments` never throws, returns at most 500 comments, at most 200 replies each, text at most 4000 characters, `resolved` true only for `=== true`, the first of a repeated id only, no extra keys.
  - `visibleComments and openCounts ignore comments on deleted slides`, count only unresolved, and count again after the slide is back.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/slide-comments.test.ts`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement the module.** Entries are `Y.Map`s with `replies: Y.Array`; writers run in `doc.transact(fn, COMMENT_ORIGIN)`; ids from `crypto.randomUUID()`, timestamps `new Date().toISOString()`. The reader accepts a `Y.Map` or a plain object (via `toJSON`) and builds each result field by field from allowlisted reads (no spreading), so unknown keys and `__proto__` cannot ride along; `at` must be a string of at most 40 characters, else `""`; ids, author names and ids are strings of at most 100 characters, else the entry is dropped.
- [ ] **Step 4: Run to see them pass, then the lib suite.** Run: `cd frontend && npx vitest run src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git add frontend/src/lib/slide-comments.ts frontend/src/lib/slide-comments.test.ts && git commit -m "feat(slides): comment model: add, reply, resolve, delete, hostile-safe reader"`

### Task 2: Comments hook and panel

**Files:**
- Create: `frontend/src/components/editors/slides/use-comments.ts`, `frontend/src/components/editors/slides/comments-panel.tsx`, `frontend/src/components/editors/slides/comments-panel.test.ts`

**Interfaces:**
- Consumes: `readComments`, `DeckComment`, `MAX_COMMENTS`, `MAX_COMMENT_TEXT` (Task 1); `SeatAvatar` (`components/presence/seat-avatar`) and `seatForUser` (`lib/seats`), as the Docs panel uses them.
- Produces:
  - `useComments(doc: Y.Doc): DeckComment[]`: re-renders on any change under the `comments` array (`observeDeep`), returns a stable array between changes (cache `readComments` by a change counter; no `toJSON` in the snapshot function).
  - `CommentsPanel(props)` where `props = { comments: DeckComment[]; slideIds: string[]; currentSlideId: string; target: { slideId: string; elementId?: string; label: string }; canWrite: boolean; onAdd(text: string): void; onReply(id: string, text: string): void; onResolve(id: string, resolved: boolean): void; onDelete(id: string): void; onDeleteReply(id: string, replyId: string): void; onJump(slideId: string, elementId?: string): void }`. It is presentational: no Yjs inside.
  - Rendering contract (what the tests pin): `<section aria-label="Comments">`; a scope switch with buttons `This slide` (default, `aria-pressed`) and `All slides`; a checkbox `Show resolved` (off); each comment an `<li data-comment={id}>` with author, a relative or ISO time, the text, a `Go to slide N` button (calls `onJump`), and, when `canWrite`, `Reply`, `Resolve` (`Reopen` when resolved) and `Delete` buttons; replies listed under it, each with `Delete reply` when `canWrite`; the composer is a `<textarea aria-label="Add a comment">` with a button `Comment on {target.label}` disabled while blank or at the cap, plus the line `This deck has the most comments it can hold.` at the cap; empty states `No comments on this slide.` / `No comments yet.`; a viewer (`canWrite` false) gets none of the composer or buttons except `Go to slide N`.

- [ ] **Step 1: Write the failing tests** (`react-dom/server` for markup, jsdom for clicks, as in `presenter-view.test.ts`): default scope shows only the current slide's open comments and `All slides` shows every visible one with its slide number; resolved ones appear only with `Show resolved`; comments on slides not in `slideIds` never appear; a comment containing `<img src=x onerror=alert(1)>` renders as text (no `img` element); a viewer sees no textarea and no write buttons; the composer button label uses `target.label`, is disabled while blank, and calls `onAdd` with the trimmed text and then clears; `Reply` opens a box that calls `onReply`; `Resolve`, `Delete`, `Delete reply` and `Go to slide 2` call their callbacks with the right ids; at `MAX_COMMENTS` comments the composer is disabled and shows the cap line; typing Delete, Backspace and Ctrl+Z in the textarea calls no callback.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/slides/comments-panel.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement `useComments` and `CommentsPanel`** to the contract above, using the project's `Button`, `Textarea` and Tailwind tokens as the Docs comment list does. The panel keeps its own UI state (scope, show-resolved, open reply box and drafts).
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/components/editors/slides/comments-panel.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(slides): comments panel and hook"` (add the three files by path).

### Task 3: Editor wiring: toolbar, thumbnail badge, composer target

**Files:**
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: Task 1 writers and `visibleComments`/`openCounts`; Task 2 `useComments` and `CommentsPanel`; the editor's existing `doc`, `deck`, `index`, `selected`/`selEls`, `readOnly`, `me`.
- Produces: a toolbar toggle `Comments` (`aria-pressed`, shows the total open count in a badge with `aria-label="{n} open comments"` when n > 0); when on, the right-hand aside (`aria-label="Properties"`) shows the panel in place of the inspector (and below the stage in the small-screen `details` block, as the inspector does); a badge on each slide thumbnail button with that slide's open count (`aria-label="{n} open comments"`, only when n > 0).

- [ ] **Step 1: Write the failing tests** in a `describe("comments in the editor")`: the toolbar button toggles the panel in place of the inspector; adding a comment from the panel stores it with the signed-in user's `id` and `display_name` and the current slide, and with `elementId` when exactly one element is selected (label `Comment on {text excerpt or type}`), slide-level when none or several are selected; the target is re-checked at submit (select an element, delete it from the doc, submit: the comment is stored without `elementId`); the thumbnail badge shows the count of open comments, drops when one is resolved, and a deleted slide's comments vanish from the badge and the toolbar count; `Go to slide 2` switches slide and selects the element when it exists; Ctrl+Z after adding a comment leaves it in place; typing Delete in the composer does not delete the selected element; a viewer sees the list and badges but no composer or buttons; a peer's comment arriving through a second synced doc appears without a reload.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/slides/slides-editor.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement the wiring.** `useComments(doc)` once in `Surface`; `slideIds` from `deck`; callbacks call the Task 1 writers with `{ id: me.id, name: me.display_name }`; derive the element label with a small local helper (text elements: first 24 characters of their text, else the element type). Do not add a keydown handler: the editor's existing `onKey` already ignores events from `textarea`, and the test above pins that.
- [ ] **Step 4: Run to see them pass, then the slides folder.** Run: `cd frontend && npx vitest run src/components/editors/slides src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(slides): comments in the editor: panel toggle, thumbnail badges"`

### Task 4: Export notice, browser check, docs

**Files:**
- Modify: `frontend/src/lib/slide-motion.ts`, `frontend/src/lib/slide-motion.test.ts`, `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`, `docs/FEATURE_GAPS.md`

**Interfaces:**
- Consumes: `leftOutOfPptx(slides)` from phase 5; `visibleComments(...).length`.
- Produces: `leftOutOfPptx(slides, commentCount = 0)` returns `["transitions"?, "animations"?, "comments"?]`, "comments" when `commentCount > 0`; the export toast `Left out of the .pptx: …` names it.

- [ ] **Step 1: Write the failing tests.** `leftOutOfPptx(slides, 2)` ends with `"comments"` and `leftOutOfPptx(slides)` is unchanged; exporting a deck with one visible comment toasts `Left out of the .pptx: comments`; one whose only comment is on a deleted slide shows no toast.
- [ ] **Step 2: Run to see them fail, then implement.** Run: `cd frontend && npx vitest run src/lib/slide-motion.test.ts src/components/editors/slides/slides-editor.test.ts`. Expected: FAIL, then PASS.
- [ ] **Step 3: Gates.** Run `make lint`, `make licences`, then `cd frontend && npx vitest run`. Expected: green. (No backend or sync change; those suites need not run.)
- [ ] **Step 4: Browser check** on a throwaway stack (main stack's db holds 5433, so use a ports override file with `services: db: ports: !override []`): `docker compose -p coedit_slidescheck -f docker-compose.yml -f <override> up -d --build`, browse `http://127.0.0.1:5173` with a new `smoke-*@example.com` account (never repeat its password). Check: comment on a slide and on a selected element; reply, resolve, reopen, delete; the thumbnail badge and toolbar count follow; `Go to slide` jumps and selects; a second private window as a second account (invited as viewer) sees comments and no write controls and receives a new comment live; Ctrl+Z does not remove a comment; typing Delete in the composer leaves the element; export shows the `comments` toast; console clean. Fix any finding test-first in its own commit. Tear down only that project: `docker compose -p coedit_slidescheck -f docker-compose.yml -f <override> down -v` (never on the main `coedit` project), and delete the `smoke-*` users if any were created in the main dev DB.
- [ ] **Step 5: Docs.** In `docs/FEATURE_GAPS.md` row 17, add "Comments on a slide or element with replies and resolve (phase 6; not exported to .pptx)" and change "Still missing" to charts. Commit with `git add -f`.
- [ ] **Step 6: Commit.** `git commit -m "feat(slides): say comments are left out of the .pptx; phase 6 docs"`
