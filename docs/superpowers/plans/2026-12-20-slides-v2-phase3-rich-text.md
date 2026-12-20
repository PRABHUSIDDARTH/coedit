# Slides v2, phase 3 (Rich text) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A text box holds rich text: per character bold, italic, underline, strikethrough, colour, highlight and size; per paragraph alignment, bullet and numbered lists and indent; links. People type in the same box live and see each other's carets.

**Architecture:** Each rich text box stores a `Y.XmlFragment` (`rich`) in its element map. While a box is being edited a TipTap editor is bound to that fragment (the same Collaboration setup Docs uses). Everything else (stage, thumbnails, Present, export, clipboard) works from a plain ProseMirror-JSON snapshot (`RichDoc`) read from the fragment by `readSlide`, and drawn by a small React renderer, so no editor exists for boxes nobody is editing. All JSON that did not come from our own editor (a peer, the clipboard, an old client, an imported file) goes through `sanitiseRich`, an allowlist, before it is stored or drawn. A v1 box keeps its `text: Y.Text` until its first edit, when its text is copied once into a new `rich` fragment in the same transaction.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, TipTap v3 (`@tiptap/y-tiptap`), pptxgenjs, vitest (+ jsdom).

**Spec:** `docs/superpowers/specs/2026-12-20-slides-v2-design.md` (goal B5; data model row `rich`; approach "A TipTap editor per text box"; the lazy-upgrade call). Phases 1 and 2 are merged.

## Global Constraints

- Additive: a v1, phase-1 or phase-2 deck (no `rich`) opens, renders, exports and edits exactly as before. `rich` present wins over `text`; while `rich` exists `text` in snapshots is `plainOf(rich)`.
- Per character: bold, italic, underline, strike, `color` (hex or `theme:<token>`), `highlight` (same), `size` (px, 8–400). Per paragraph: `textAlign` (`left|center|right`), list (bullet or numbered, nested up to 4 deep via TipTap's list nesting), `indent` (0–6 steps of 40 px, plain paragraphs only). Link: `href` limited to `http:`, `https:` or `mailto:`.
- Box-level `color`, `fontSize`, `bold`, `italic`, `align`, `font` stay as the defaults a run falls back to. Marks only add; they never remove a box default.
- `RichDoc` limits, applied by `sanitiseRich`: depth ≤ 6, nodes ≤ 5 000, total characters ≤ 100 000. Over the limit: truncate at the limit, never throw.
- Colours and fonts from outside are accepted only as `#rgb`, `#rrggbb`, `theme:<known token>` and the app's known font names (`safeColour`, `safeFont`); never an arbitrary CSS string (phase 2 review: a pasted `url(...)` colour reached every collaborator).
- New dependencies, all MIT and from the TipTap family already in the stack: `@tiptap/extension-text-style`, `@tiptap/extension-highlight`, `@tiptap/extension-text-align` (same `^3.34.0` as the others). README note, `make licences` green, no `@tiptap-pro/*`.
- No backend or sync change. Viewers see rich text and cannot edit it. Limits unchanged (200 slides, 500 elements, 8 MiB sync message).
- `make test` and `make lint` green; one commit per green task (AGENTS.md).

## Review Focus

1. Hostile or broken rich JSON (deep nesting, 10 000 paragraphs, unknown node or mark types, `javascript:` link, `url(...)` colour, `NaN`/huge size, `text` that is not a string) from a peer, the clipboard or an imported file: `sanitiseRich` returns a bounded, allowlisted doc or `null`; rendering and export never throw (Tasks 1, 3, 6, 7).
2. Two people enter edit mode on the same v1 box at the same moment: both upgrade; one `rich` wins. The result converges to one fragment containing the original text exactly once, never empty and never duplicated (Task 2).
3. A phase-2 client still open on the deck: it reads `text`, so leaving edit mode mirrors the plain text into `text` (Task 4). A box edited by a newer client does not show stale text there.
4. A hand-picked run colour or highlight survives a theme change; a palette colour (`theme:` token) follows it (Tasks 1, 3).
5. Copy, duplicate slide, paste into another deck and pptx round trip keep rich content and never carry the same Yjs type into two places (Yjs throws on that) (Tasks 2, 6, 7).

---

### Task 1: Rich model, schema and sanitiser

**Files:**
- Create: `frontend/src/lib/slide-rich.ts`, `frontend/src/lib/slide-rich.test.ts`
- Modify: `frontend/src/lib/slide-themes.ts` (+ its test), `frontend/src/lib/slide-clipboard.ts`, `frontend/package.json` + lockfile, `README.md`

**Interfaces:**
- Produces, in `slide-themes.ts`: `safeColour(v: unknown, fallback = ""): string`, `safeFont(v: unknown): string` (moved out of `slide-clipboard.ts`, which now imports them).
- Produces, in `slide-rich.ts`:
  - `interface RichNode { type: string; attrs?: Record<string, unknown>; content?: RichNode[]; text?: string; marks?: { type: string; attrs?: Record<string, unknown> }[] }`
  - `type RichDoc = { type: "doc"; content: RichNode[] }`
  - `const RICH_EXTENSIONS: Extensions` (TipTap `Document, Paragraph, Text, HardBreak, Bold, Italic, Underline, Strike, Link, TextStyle, Color, FontSize, Highlight.configure({ multicolor: true }), TextAlign.configure({ types: ["paragraph"] }), BulletList, OrderedList, ListItem`, plus a small `Indent` attribute extension on `paragraph`; no headings, quotes or code)
  - `RICH_LIMITS = { depth: 6, nodes: 5000, chars: 100000, sizeMin: 8, sizeMax: 400, indentMax: 6 }`
  - `sanitiseRich(v: unknown): RichDoc | null`, `richFromText(text: string): RichDoc` (one paragraph per `\n`), `plainOf(doc: RichDoc): string` (paragraphs and list items joined by `\n`)
  - `readRich(frag: Y.XmlFragment): RichDoc` (via `yXmlFragmentToProsemirrorJSON`, then `sanitiseRich`; an empty or unreadable fragment gives one empty paragraph), `writeRich(frag: Y.XmlFragment, doc: RichDoc): void` (clears the fragment, then `prosemirrorJSONToYXmlFragment(getSchema(RICH_EXTENSIONS), doc, frag)`; the fragment must already be integrated in a Y.Doc)
  - `interface Run { text: string; bold: boolean; italic: boolean; underline: boolean; strike: boolean; color: string; highlight: string; size: number; href: string }` and `interface Para { runs: Run[]; align: Align | ""; list: "" | "bullet" | "number"; level: number; indent: number; n: number }`, `flattenRich(doc: RichDoc): Para[]` (list items become paragraphs with `list`, `level` from nesting, `n` the 1-based number within an ordered list; `color`/`highlight` pass through `safeColour`, `size` is 0 when unset)

- [ ] **Step 1: Write the failing tests** in `slide-rich.test.ts` and extend `slide-themes.test.ts`:
  - `safeColour("url(https://x)")` → `""`; `safeColour("#ABC")` → `"#ABC"`; `safeColour("theme:accent2")` kept; `safeColour("theme:evil", "#000")` → `"#000"`; `safeFont("x;background:url(//t)")` → `""`.
  - `richFromText("a\nb")` has two paragraphs; `plainOf(richFromText("a\n\nb"))` is `"a\n\nb"`.
  - `sanitiseRich` drops an unknown node type and unknown mark, drops a `link` mark whose `href` is `javascript:alert(1)`, keeps `https://a.b`, clamps `size` 9999 → 400 and `NaN` → dropped, replaces a `url(...)` colour with nothing, truncates 6 000 paragraphs to the node limit and 200 000 characters to the character limit, cuts nesting at depth 6, and returns `null` for `null`, a string and `{type:"x"}`.
  - Round trip: `writeRich` of a doc with a bold+coloured run, a centred paragraph, a nested bullet list and an indented paragraph into a fragment of a fresh `Y.Doc`, then `readRich`, deep-equals the input.
  - `flattenRich` numbers an ordered list 1, 2, 3 and gives a nested bullet `level: 1`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/lib/slide-rich.test.ts src/lib/slide-themes.test.ts` — Expected: FAIL (modules and exports missing).
- [ ] **Step 3: Install and implement.** `pnpm add @tiptap/extension-text-style @tiptap/extension-highlight @tiptap/extension-text-align`; add one line to the README's dependency notes naming them (MIT, TipTap). Implement the interfaces above; `sanitiseRich` is a recursive walk with a shared node counter and character budget, allowlisting node types `doc, paragraph, text, hardBreak, bulletList, orderedList, listItem` and mark types `bold, italic, underline, strike, link, textStyle, highlight`. Move `colour` and `font` from `slide-clipboard.ts` into `slide-themes.ts` as `safeColour` and `safeFont` and update the clipboard import.
- [ ] **Step 4: Run** the two test files, then `npx vitest run` and `make licences` — Expected: PASS, suite green, licences OK.
- [ ] **Step 5: Commit** `feat(slides): rich text model, schema and sanitiser`.

### Task 2: Rich text in the deck

**Files:**
- Modify: `frontend/src/lib/slides.ts`, `frontend/src/lib/slides.test.ts`, `frontend/src/lib/slide-clipboard.ts`, `frontend/src/lib/slide-clipboard.test.ts`

**Interfaces:**
- Consumes: Task 1 (`RichDoc`, `readRich`, `writeRich`, `richFromText`, `plainOf`, `sanitiseRich`).
- Produces: `SlideElement.rich: RichDoc | null` (default `null`; `readSlide` fills it from the element's `rich` fragment and then sets `text = plainOf(rich)`); `ensureRich(doc: Y.Doc, slideId: string, id: string): Y.XmlFragment | null` (one `editDeck` transaction: if the element has no `rich`, create the fragment, `set` it on the element, then `writeRich(frag, richFromText(current text))`; if it has one, return it; `null` for a missing element or a non-text type); `ElementPatch` stays free of `rich`. `duplicateSlide`, `loadDeck` (`ImportedElement.rich?: RichDoc`) and `pasteElements` write a **new** fragment with `writeRich`, never reuse a Y type. `serializeElements` includes `rich`; `parseClipboard` passes it through `sanitiseRich`; the plain-text clipboard fallback uses `plainOf`.

- [ ] **Step 1: Write the failing tests:**
  - `ensureRich` on a v1 box "Hello\nWorld" gives a fragment whose `readRich` plain text is `"Hello\nWorld"`; calling it again returns the same fragment and the text is not doubled; `readSlide` then reports `rich` non-null and `text === "Hello\nWorld"`; one undo step reverts to no `rich` (wait 450 ms after setup as phase 2's tests do).
  - Concurrent upgrade (Review Focus 2): two `Y.Doc`s synced via `Y.applyUpdate` in both directions, each calls `ensureRich` on the same box before seeing the other; after exchanging updates both docs read the same `rich` and `plainOf` equals the original text exactly once.
  - `duplicateSlide` of a slide with a rich box gives a box whose `rich` equals the source's and edits to the copy's fragment leave the source unchanged (no shared Yjs type, no throw).
  - `readSlide` of a v1 element: `rich` is `null`, `text` unchanged. A fragment holding hostile JSON (an unknown mark written straight into the fragment) reads back sanitised.
  - Clipboard: `serializeElements` then `parseClipboard` keeps bold runs; a payload with `rich` containing `javascript:` link comes back without the link; pasting a rich element into another `Y.Doc` yields a rich box with the same plain text.
- [ ] **Step 2: Run** `npx vitest run src/lib/slides.test.ts src/lib/slide-clipboard.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces above. `readSlide` stays a pure read. Keep the 500-element and 8 MiB limits untouched.
- [ ] **Step 4: Run** the two files, then the full frontend suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): rich fragment in text boxes, lazy upgrade, duplicate and paste`.

### Task 3: Draw rich text (stage, thumbnails, Present)

**Files:**
- Create: `frontend/src/components/editors/slides/rich-text.tsx`, `frontend/src/components/editors/slides/rich-text.test.ts`
- Modify: `frontend/src/components/editors/slides/slide-view.tsx`, `frontend/src/components/editors/slides/slide-view.test.ts`

**Interfaces:**
- Consumes: Task 1 `flattenRich`, `Para`, `Run`; Task 2 `SlideElement.rich`; `resolveColor`, `textStyle`.
- Produces: `RichText({ doc, theme, box }: { doc: RichDoc; theme: SlideTheme; box: SlideElement })` returning paragraphs, `ul`/`ol` wrappers for consecutive list paragraphs, and `span`s per run; `ElementView` uses it when `e.rich` is set (the v1 `<span>{e.text}</span>` path is untouched when it is `null`); the empty-placeholder prompt shows when `plainOf(rich)` is empty.

- [ ] **Step 1: Write the failing tests** (`react-dom/server`, no DOM library):
  - A run with `bold`, `underline`, `strike`, a hex colour and a size renders `font-weight:700`, `text-decoration:underline line-through` (both on one span), the colour and `font-size`.
  - Highlight renders as `background-color`; a `theme:accent2` run colour resolves through the theme, and rendering the same doc with another theme gives a different colour while a hex run colour is identical in both (Review Focus 4).
  - A link renders `<a href=… rel="noopener noreferrer" target="_blank">` for `https://`; a `javascript:` href renders as plain text with no `<a>`.
  - A two-item ordered list renders `<ol>` with two `<li>`; a nested bullet renders a nested `<ul>`; indent 2 gives `padding-left:80px`; paragraph `align` overrides the box's.
  - A box with `rich: null` renders exactly as before (existing `slide-view` tests unchanged); an empty-rich placeholder shows its prompt only with `prompts`.
  - 6 000 paragraphs render without throwing (already truncated by `sanitiseRich`; assert the output length is bounded).
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides/rich-text.test.ts src/components/editors/slides/slide-view.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** `RichText` and wire it into `ElementView`; box-level typography stays on the container so runs inherit it. Wrapping, overflow and `lineHeight` stay as in the v1 box. Run styles are inline; nothing is injected as HTML.
- [ ] **Step 4: Run** the two files and the full suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): draw rich text on the stage, thumbnails and Present`.

### Task 4: The in-box editor

**Files:**
- Create: `frontend/src/components/editors/slides/rich-editor.tsx`, `frontend/src/components/editors/slides/rich-editor.test.ts`
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: `ensureRich`, `RICH_EXTENSIONS`, `plainOf`, `readRich`, `setText`; the collab session (`doc`, `provider`, awareness user) the slides editor already receives, as `doc-editor.tsx:78-100` uses it.
- Produces: `RichEditor({ fragment, session, style, onReady, onExit })`: TipTap `useEditor` with `[...RICH_EXTENSIONS, Collaboration.configure({ fragment }), CollaborationCaret.configure({ provider, user })]`, `immediatelyRender: false`, `editable` only when not read-only, styled with the box's `textStyle` and rect; `onReady(editor)` hands the editor up for the toolbar (Task 5); `onExit()` on Escape or blur outside the box and its toolbar. On exit the plain text is mirrored: `setText(textYText, plainOf(readRich(fragment)))` in one `editDeck` (Review Focus 3).
- `slides-editor.tsx`: entering edit mode on a text box calls `ensureRich` and mounts `RichEditor` instead of the `<textarea>`; the `editRef` flush-on-unmount hack and `setElementText` call go away for rich boxes (Yjs writes live). A new box still starts with `TEXT_PLACEHOLDER` selected so typing replaces it. Ruling to ledger: inside the editor, Ctrl/⌘+Z and Ctrl/⌘+Shift+Z are TipTap's own (`undoRedo` left on through Collaboration's `yUndoPlugin`, scoped to the fragment); the deck history (`createDeckHistory`) still owns everything outside edit mode. The root `onKey`, `onCopy`, `onCut`, `onPaste` already ignore `[contenteditable]`; keep that.

- [ ] **Step 1: Write the failing tests** (jsdom, as `slides-editor.test.ts` does):
  - Double-clicking a v1 text box mounts a `[contenteditable]` (role `textbox`, `aria-label` "Edit text") and the box now has a `rich` fragment; typing via the editor's `commands.insertContent("x")` is visible in `readSlide(...).text`.
  - Escape leaves edit mode and the element's `text` Y.Text equals the plain text (mirror, Review Focus 3).
  - A viewer (`readOnly`) double-click does not enter edit mode.
  - Arrow keys, Delete and Ctrl+D typed inside the editor do not move, delete or duplicate the selected element (extends the phase-2 test).
  - Two clients: typing in the same box from two `Y.Doc`s synced both ways converges to the same text, and the second client's awareness user appears in the first editor's collaboration-caret state.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides` — Expected: FAIL.
- [ ] **Step 3: Implement** `RichEditor` and the editor wiring above.
- [ ] **Step 4: Run** `npx vitest run` — Expected: PASS, including every phase-1 and phase-2 test.
- [ ] **Step 5: Commit** `feat(slides): edit text boxes with a collaborative rich editor`.

### Task 5: Formatting controls

**Files:**
- Create: `frontend/src/components/editors/slides/format-bar.tsx`, `frontend/src/components/editors/slides/format-bar.test.ts`
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: the `Editor` from `onReady`; `safeColour`; the theme palette already used by the inspector colour pickers.
- Produces: `FormatBar({ editor, theme }: { editor: Editor; theme: SlideTheme })`, shown above the stage while a box is being edited, with buttons (each `aria-label` and `aria-pressed` reflecting the selection via `useEditorState`): Bold, Italic, Underline, Strikethrough, Text colour (palette swatches as `theme:` tokens plus a hex input checked by `safeColour`), Highlight (same), Font size (number input 8–400, plus smaller/larger steps of 2), Align left/centre/right, Bulleted list, Numbered list, Indent, Outdent, Link (a small inline URL field; empty removes; only `http(s)`/`mailto:` accepted, else the field shows an error and nothing is set). Tab and Shift+Tab inside the editor sink/lift a list item, or change `indent` of a plain paragraph. Outside edit mode the existing inspector controls keep patching the box defaults, unchanged. Ruling to ledger: a box-level bold/colour/size applies to runs without their own mark; marks the user set on runs keep (anti-goal: a theme or box change must not rewrite colours chosen by hand).

- [ ] **Step 1: Write the failing tests:** with a headless editor on a fragment (select-all, then command): Bold sets the bold mark and `aria-pressed` turns true; Underline plus Strike coexist; Text colour `theme:accent2` stores the token, a hex stores the hex, `url(x)` stores nothing; size 9999 clamps to 400; centre align sets `textAlign` on every selected paragraph; Numbered list wraps in `orderedList`, Tab in the second item nests it, Shift+Tab lifts it; Indent on a plain paragraph sets `indent: 1` and stops at 6; Link accepts `https://a.b`, rejects `javascript:alert(1)` with an error and no mark; an empty selection with a command toggles stored marks (typing after Bold is bold). In the editor: while editing, the format bar is present with toolbar `role="toolbar"`; outside edit mode it is absent.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides/format-bar.test.ts src/components/editors/slides/slides-editor.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** `FormatBar` and mount it from `slides-editor.tsx`; clicks on the bar must not blur the editor (`onMouseDown` `preventDefault` on the bar, inputs excepted).
- [ ] **Step 4: Run** the full suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): rich text formatting bar`.

### Task 6: Export rich text to .pptx

**Files:**
- Modify: `frontend/src/lib/pptx.ts`, `frontend/src/lib/pptx.test.ts`

**Interfaces:**
- Consumes: `flattenRich`, `Para`, `Run`, `SlideElement.rich`.
- Produces: for a text box with `rich`, `slide.addText(runs, opts)` where `runs` is an array of pptxgenjs text objects: `text`, `options: { bold, italic, underline: { style: "sng" } when set, strike: "sngStrike", color, highlight, fontSize: size * 0.75, hyperlink: { url }, breakLine: true on the last run of a paragraph, bullet: { type: "number" } or `true`, indentLevel: level, align, paraSpaceAfter: 0 }`. A run colour that is a `theme:` token resolves through the deck theme at export; `indent` becomes `indentLevel` for plain paragraphs. Boxes without `rich` export exactly as before (existing tests unchanged). An empty rich placeholder is skipped as an empty v1 one is.

- [ ] **Step 1: Write the failing tests** (read the exported zip's `slide1.xml`, as the existing tests do): a bold+underlined+coloured run gives `b="1"`, `u="sng"` and the `srgbClr`; two paragraphs give two `<a:p>`; a bullet list gives `<a:buChar`, a numbered one `<a:buAutoNum`; a link gives a `hlinkClick` and a relationship to the URL; a `javascript:` href (hand-built `rich`) produces no hyperlink; 3 000-paragraph rich still exports; a v1 box's XML is byte-for-byte the phase-2 output (snapshot compared to the output of `main`'s exporter on the same deck, kept as a string fixture in the test).
- [ ] **Step 2: Run** `npx vitest run src/lib/pptx.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** the run mapping in the text branch of `exportPptx`.
- [ ] **Step 4: Run** the file and the full suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): export rich text to .pptx`.

### Task 7: Import rich text from .pptx

**Files:**
- Modify: `frontend/src/lib/pptx.ts`, `frontend/src/lib/pptx.test.ts`

**Interfaces:**
- Consumes: the importer's `dropped` report (`drop(what)`), `ImportedElement.rich`, `richFromText`, `sanitiseRich`.
- Produces: for each imported text shape, `rich` built from `a:p` / `a:r`: `rPr@b`, `@i`, `@u` (not `none`), `@strike` (not `noStrike`), `@sz/100` pt → px (`× 4/3`, clamped 8–400), `solidFill/srgbClr` → hex, `a:highlight`, `pPr@algn` (`l|ctr|r`), `pPr@lvl` → `indent` for plain paragraphs, `a:buChar` → bullet list item, `a:buAutoNum` → numbered list item (nesting from `lvl`). `a:br` → hard break. Hyperlinks need the slide's relationships, which the importer does not read: the text is kept as plain text and `1 × hyperlink (kept as plain text)` is added to `dropped`. `text` stays `plainOf(rich)`; the box defaults (`bold`, `fontSize`, `color`, `align`) still come from the first run as today.

- [ ] **Step 1: Write the failing tests:** export a rich deck with Task 6, import it with `importPptx`, and assert runs, alignment, a nested numbered list and an indented paragraph survive (compare `flattenRich` before and after); a hand-built slide XML with `b="1" u="sng" sz="2400"` gives bold, underline, `size` 32; a run with `strike="sngStrike"` sets strike; a `hlinkClick` run imports its text and reports the dropped link; a hostile `sz="99999999"`, `srgbClr val="url(x)"` and 5 000 paragraphs import bounded and sanitised; a shape with no `rPr` at all imports exactly as before (`rich` has plain runs, `text` unchanged).
- [ ] **Step 2: Run** `npx vitest run src/lib/pptx.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** the paragraph and run reader; pass every built doc through `sanitiseRich`; `loadDeck` already writes `rich` (Task 2).
- [ ] **Step 4: Run** the file and the full suite — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): import rich text from .pptx`.

### Task 8: Gates, browser check and docs

**Files:**
- Modify: `docs/FEATURE_GAPS.md` (force-add: `docs/` is excluded)

- [ ] **Step 1: Run the gates:** `make lint` and `make licences`; frontend `cd frontend && npx vitest run`; backend `cd backend && uv run pytest -q`; sync `cd sync && npm test`. If `make test` collides on port 5433 with a throwaway stack, run the three parts directly and say so. Expected: all green.
- [ ] **Step 2: Browser check** on a throwaway stack (`docker compose -p coedit_slidescheck up -d --build`, then `down -v` on that project only; never the main `coedit` project; `127.0.0.1` for the pane; `smoke-*` users): open a phase-1 deck and a phase-2 deck unchanged; type in a new box; bold, underline, colour, highlight, size, centre; a bulleted and a numbered list with Tab nesting; a link (Ctrl/⌘+click opens it only in Present); Escape and click away; thumbnail and Present match the stage; switch theme (palette colours follow, a hex colour stays); copy, paste onto another slide and into another deck; duplicate slide; a second browser profile (`localhost` against `127.0.0.1`) typing in the same box shows a caret in their seat colour; export, then import the .pptx; no console errors. State what the pane could not drive.
- [ ] **Step 3: Update `docs/FEATURE_GAPS.md`** slides row: rich text done; still missing tables, crop, transitions, animations, presenter view, comments, charts.
- [ ] **Step 4: Commit** `docs: slides v2 phase 3 status in FEATURE_GAPS` and fix anything the browser check found in its own commit with a test that failed first.
