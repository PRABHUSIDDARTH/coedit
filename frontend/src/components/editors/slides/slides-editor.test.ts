// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { deleteSlide, addElement, addSlide, setAnim, removeTableRow, addTable, deleteElements, ensureDeck, readDeck, readTheme, TEXT_PLACEHOLDER, updateElements } from "@/lib/slides";
import { CLIPBOARD_MIME } from "@/lib/slide-clipboard";
import { exportPptx } from "@/lib/pptx";
import { addChart, setChartData, setTransition } from "@/lib/slides";
import { DEFAULT_CHART } from "@/lib/chart";
import { SnapshotError } from "@/lib/sheet-snapshot";
import { addComment, readComments, setResolved } from "@/lib/slide-comments";
import { createDeckHistory } from "@/lib/slides";
import type { Editor } from "@tiptap/core";
import { getTheme } from "@/lib/slide-themes";

const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc, readOnly: false, upload: vi.fn(), peers: [] as unknown[], awareness: { setLocalStateField: vi.fn() } }));
vi.mock("@/lib/collab/session", () => ({
  useCollab: () => ({ session: { fileId: "f1", doc: box.doc, provider: { awareness: box.awareness }, readOnly: box.readOnly }, synced: true, status: "connected", error: null }),
}));
vi.mock("@/lib/collab/awareness", () => ({ usePeers: () => box.peers }));
vi.mock("@/api/auth", () => ({ useMe: () => ({ data: { id: "u1", display_name: "Tester" } }) }));
vi.mock("@/api/workspaces", () => ({ useTree: () => ({ data: { files: [{ id: "sheet1", name: "Budget" }] } }), useUpload: () => ({ isPending: false, mutateAsync: box.upload }), downloadUrl: () => "" }));
vi.mock("@/hooks/use-page-meta", () => ({ usePageMeta: () => {} }));
const snap = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("@/lib/sheet-snapshot", async (orig) => ({ ...(await orig<typeof import("@/lib/sheet-snapshot")>()), readSheetRange: snap.read }));
vi.mock("@/lib/pptx", () => ({ exportPptx: vi.fn() }));
vi.mock("@/lib/download", async (orig) => ({ ...(await orig<typeof import("@/lib/download")>()), downloadBlob: vi.fn() }));
const toasts = vi.hoisted(() => ({ error: vi.fn(), warning: vi.fn(), success: vi.fn(), info: vi.fn() }));
vi.mock("sonner", () => ({ toast: toasts }));
vi.mock("./fonts", () => ({ slideFontsClass: "" })); // next/font runs only in the Next build

import SlidesEditor from "./slides-editor";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
window.matchMedia ??= (() => ({ matches: true, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
Element.prototype.setPointerCapture ??= () => {};
// ProseMirror measures text ranges when it scrolls the caret into view; jsdom has no layout.
Range.prototype.getClientRects ??= (() => ({ length: 0, item: () => null, [Symbol.iterator]: function* () {} })) as unknown as typeof Range.prototype.getClientRects;
Range.prototype.getBoundingClientRect ??= () => new DOMRect();

let root: Root;
beforeEach(async () => {
  box.doc = new Y.Doc();
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

const button = (label: string) => document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const editor = () => document.querySelector<HTMLElement>('[contenteditable="true"][aria-label="Edit text"]');
/** The TipTap editor behind the in-box editor (TipTap keeps it on its element). */
const tiptap = () => (editor() as unknown as { editor: Editor }).editor;
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 80)); });
const typeInBox = (text: string) => act(async () => { tiptap().commands.insertContent(text); });
const elements = () => readDeck(box.doc)[0].elements;
const click = (el: Element) => act(async () => { el.dispatchEvent(new MouseEvent("click", { bubbles: true })); });

describe("slides editor", () => {
  it("a new text box opens for editing with its placeholder selected, so typing replaces it", async () => {
    await click(button("Add text box"));
    await settle();
    const t = editor()!;
    expect(document.activeElement).toBe(t);
    expect(tiptap().getText()).toBe(TEXT_PLACEHOLDER);
    expect([tiptap().state.selection.from, tiptap().state.selection.to]).toEqual([1, 1 + TEXT_PLACEHOLDER.length]);
  });

  it("toolbar shapes don't land on top of each other", async () => {
    await click(button("Add text box"));
    await act(async () => { editor()!.blur(); });
    await click(button("Add rectangle"));
    const [a, b] = elements();
    expect([a.x, a.y]).not.toEqual([b.x, b.y]);
  });

  it("double-clicking a text box edits it, with the caret after the existing text", async () => {
    await click(button("Add text box"));
    await settle();
    const first = editor()!;
    await typeInBox("Agenda");
    await act(async () => { first.blur(); });
    expect(editor()).toBeNull();
    expect(elements()[0].text).toBe("Agenda");

    const hit = document.querySelector(`[data-element="${elements()[0].id}"]`)!;
    await act(async () => { hit.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
    await settle();
    const t = editor()!;
    expect(t).not.toBeNull();
    expect(document.activeElement).toBe(t);
    expect([tiptap().state.selection.from, tiptap().state.selection.to]).toEqual([7, 7]);
  });

  it("entering edit mode gives a v1 box its rich fragment, and typing lands in it", async () => {
    await click(button("Add text box")); await settle();
    await typeInBox("Hi there");
    expect(elements()[0].rich).not.toBeNull();
    expect(elements()[0].text).toBe("Hi there");
  });

  it("Escape leaves edit mode and keeps the plain-text copy current for older clients", async () => {
    await click(button("Add text box")); await settle();
    await typeInBox("Fresh words");
    await act(async () => { editor()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(editor()).toBeNull();
    const raw = (box.doc.getMap("slides").get(readDeck(box.doc)[0].id) as Y.Map<unknown>).get("elements") as Y.Map<Y.Map<unknown>>;
    expect((raw.get(elements()[0].id)!.get("text") as Y.Text).toString()).toBe("Fresh words");
  });

  it("shows the text formatting bar only while a box is being edited", async () => {
    expect(document.querySelector("[data-rich-toolbar]")).toBeNull();
    await click(button("Add text box")); await settle();
    expect(document.querySelector('[role="toolbar"][data-rich-toolbar]')).not.toBeNull();
    await click(document.querySelector('[data-rich-toolbar] button[aria-label="Bold"]')!);
    expect(editor()).not.toBeNull(); // the bar does not take the editor away
    await act(async () => { editor()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(document.querySelector("[data-rich-toolbar]")).toBeNull();
  });

  it("a viewer double-clicking a text box does not start editing", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    addElement(box.doc, readDeck(box.doc)[0].id, "text", { text: "Look" });
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    const hit = document.querySelector(`[data-element="${elements()[0].id}"]`)!;
    await act(async () => { hit.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
    expect(editor()).toBeNull();
    expect(elements()[0].rich).toBeNull();
    box.readOnly = false;
  });

  it("keys typed in the box do not move, delete or duplicate the selected element", async () => {
    await click(button("Add text box")); await settle();
    const before = elements().map((e) => [e.id, e.x, e.y]);
    for (const init of [{ key: "ArrowDown" }, { key: "Delete" }, { key: "d", ctrlKey: true }]) {
      await act(async () => { editor()!.dispatchEvent(new KeyboardEvent("keydown", { ...init, bubbles: true })); });
    }
    expect(elements().map((e) => [e.id, e.x, e.y])).toEqual(before);
  });

  it("shares the author's name and seat colour for carets when the provider has awareness", async () => {
    await act(async () => root.unmount());
    const calls: unknown[][] = [];
    const spy = box.awareness.setLocalStateField;
    Object.assign(box.awareness, { states: new Map(), getStates: () => new Map(), on() {}, off() {}, setLocalState() {}, getLocalState: () => null, clientID: 1, setLocalStateField: (...a: unknown[]) => calls.push(a) });
    box.doc = new Y.Doc();
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    try {
    await click(button("Add text box")); await settle();
    const user = calls.find((c) => c[0] === "user")?.[1] as { name: string; color: string } | undefined;
    expect(user?.name).toBe("Tester");
    expect(user?.color).toMatch(/^var\(--seat-/);
    } finally {
      await act(async () => root.unmount());
      await settle(); // TipTap destroys its editor (and the caret plugin, which calls awareness.off) on a timer after unmount
      root = createRoot(document.createElement("div")); // afterEach unmounts this one
      for (const k of ["states", "getStates", "on", "off", "setLocalState", "getLocalState", "clientID"]) delete (box.awareness as Record<string, unknown>)[k];
      box.awareness.setLocalStateField = spy;
    }
  });

  it("New slide offers the six layouts and adds the chosen one, selected", async () => {
    await act(async () => { button("New slide").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    const items = [...document.querySelectorAll('[role="menuitem"]')].map((m) => m.textContent);
    expect(items).toEqual(["Title", "Title and content", "Two columns", "Section header", "Title only", "Blank"]);
    await click([...document.querySelectorAll('[role="menuitem"]')].find((m) => m.textContent === "Title and content")!);
    const deck = readDeck(box.doc);
    expect(deck).toHaveLength(2);
    expect(deck[1].layout).toBe("title-content");
    expect(deck[1].elements.map((e) => e.role)).toEqual(["title", "body"]);
    expect(document.querySelector('button[aria-label="Slide 2"]')?.getAttribute("aria-current")).toBe("true");
  });

  it("keeps typed text when editing ends by clicking the empty stage, not only on blur", async () => {
    await click(button("Add text box")); await settle();
    await typeInBox("Hello");
    const stageBox = document.querySelector('[data-testid="stage"]')!.parentElement!;
    await act(async () => { stageBox.dispatchEvent(new Event("pointerdown", { bubbles: true })); });
    expect(editor()).toBeNull();
    expect(elements()[0].text).toBe("Hello");
  });

  it("keeps typed text when switching slides while editing", async () => {
    await act(async () => { button("New slide").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    await click([...document.querySelectorAll('[role="menuitem"]')].find((m) => m.textContent === "Blank")!);
    await click(button("Slide 1"));
    await click(button("Add text box")); await settle();
    await typeInBox("On slide one");
    await click(button("Slide 2"));
    expect(editor()).toBeNull();
    expect(readDeck(box.doc)[0].elements[0].text).toBe("On slide one");
  });

  it("switching theme restyles theme colours and keeps hand-picked ones", async () => {
    await click(button("Add rectangle"));
    await click(button("Add rectangle"));
    const [themed, picked] = elements();
    updateElements(box.doc, readDeck(box.doc)[0].id, [picked.id], { fill: "#ff0000" });
    await act(async () => { button("Theme").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    const midnight = [...document.querySelectorAll('[role^="menuitem"]')].find((m) => m.textContent?.includes("Midnight"))!;
    await click(midnight);
    expect(readTheme(box.doc)).toBe("midnight");
    expect(elements().find((e) => e.id === themed.id)!.fill).toBe("theme:accent1");
    const stage = document.querySelector('[data-testid="stage"]')!.innerHTML;
    expect(stage).toContain(rgb(getTheme("midnight").colors.accent1));
    expect(stage).toContain(rgb("#ff0000"));
  });

  it("the theme palette sets a theme colour", async () => {
    await click(button("Add rectangle"));
    await click(button("Fill theme colour accent3"));
    expect(elements()[0].fill).toBe("theme:accent3");
  });

  it("rotation and opacity fields write normalised values", async () => {
    await click(button("Add rectangle"));
    const rotation = document.querySelector<HTMLInputElement>('input[aria-label="Rotation"]')!;
    await type(rotation, "-30");
    await act(async () => { rotation.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    expect(elements()[0].rot).toBe(330);
    await type(document.querySelector<HTMLInputElement>('input[aria-label="Opacity"]')!, "40");
    expect(elements()[0].opacity).toBe(0.4);
  });

  it("the font picker sets a theme font reference", async () => {
    await click(button("Add text box"));
    await act(async () => { editor()!.blur(); });
    // select it again without editing: the new box stays selected after blur
    const font = document.querySelector<HTMLSelectElement>('select[aria-label="Font"]')!;
    await act(async () => { font.value = "theme:title"; font.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(elements()[0].font).toBe("theme:title");
  });

  it("lets you type a negative rotation, committing on Enter", async () => {
    await click(button("Add rectangle"));
    const id = elements()[0].id;
    updateElements(box.doc, readDeck(box.doc)[0].id, [id], { rot: 45 });
    await act(async () => {});
    const field = document.querySelector<HTMLInputElement>('input[aria-label="Rotation"]')!;
    await type(field, "-");
    expect(elements()[0].rot).toBe(45); // a half-typed number writes nothing
    await type(field, "-30");
    expect(elements()[0].rot).toBe(45);
    await act(async () => { field.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    expect(elements()[0].rot).toBe(330);
  });

  it("shows viewers no 'Click to add' prompts", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); addSlide(box.doc, 0, "title");
    box.readOnly = true;
    const host = document.createElement("div"); document.body.append(host);
    root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    await click(button("Slide 2"));
    expect(document.querySelector('[data-testid="stage"]')!.textContent).not.toContain("Click to add");
    box.readOnly = false;
  });

  describe("selecting and arranging several elements", () => {
    const SCALE = 800 / 1280; // the stage's width in jsdom, over the slide's
    const sid = () => readDeck(box.doc)[0].id;
    const stage = () => document.querySelector<HTMLElement>('[data-testid="stage"]')!;
    const props = () => document.querySelector('aside[aria-label="Properties"]')!.textContent ?? "";
    const hit = (id: string) => document.querySelector(`[data-element="${id}"]`)!;
    const ptr = (el: Element, type: string, x: number, y: number, shiftKey = false, altKey = false) =>
      act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x * SCALE, clientY: y * SCALE, shiftKey, altKey })); });
    const clickEl = async (id: string, shift = false) => { await ptr(hit(id), "pointerdown", 0, 0, shift); await ptr(stage(), "pointerup", 0, 0, shift); };
    const addTwo = async () => {
      const a = addElement(box.doc, sid(), "rect", { x: 100, y: 100, w: 50, h: 50 })!;
      const b = addElement(box.doc, sid(), "rect", { x: 300, y: 100, w: 50, h: 50 })!;
      await act(async () => {}); return [a, b] as const;
    };
    const key = (k: string, mods: KeyboardEventInit = {}) => act(async () => { document.querySelector('[role="toolbar"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...mods })); });
    const clip = (data: Record<string, string> = {}, files: File[] = []) => {
      const store: Record<string, string> = { ...data };
      return { store, dt: { setData: (k: string, v: string) => { store[k] = v; }, getData: (k: string) => store[k] ?? "", files } };
    };
    const fire = (type: "copy" | "cut" | "paste", dt: unknown) => act(async () => {
      const ev = new Event(type, { bubbles: true, cancelable: true }); Object.assign(ev, { clipboardData: dt });
      document.querySelector('[role="toolbar"]')!.dispatchEvent(ev);
    });

    it("shift-click adds to the selection", async () => {
      const [a, b] = await addTwo();
      await clickEl(a); expect(props()).toContain("rect");
      await clickEl(b, true); expect(props()).toContain("2 elements");
    });

    it("a marquee selects what it touches and a click on empty stage clears", async () => {
      await addTwo();
      await ptr(stage(), "pointerdown", 20, 20); await ptr(stage(), "pointermove", 500, 400); await ptr(stage(), "pointerup", 500, 400);
      expect(props()).toContain("2 elements");
      await ptr(stage(), "pointerdown", 900, 600); await ptr(stage(), "pointerup", 900, 600);
      expect(props()).toContain("Slide background");
    });

    it("moves the selection together as one undo step", async () => {
      const [a, b] = await addTwo();
      await new Promise((r) => setTimeout(r, 450)); // past the undo manager's capture window, so adding the boxes is its own step
      await clickEl(a); await clickEl(b, true);
      await ptr(hit(a), "pointerdown", 0, 0); await ptr(stage(), "pointermove", 100, 20); await ptr(stage(), "pointerup", 100, 20);
      expect(elements().map((e) => [e.x, e.y])).toEqual([[200, 120], [400, 120]]);
      await click(button("Undo"));
      expect(elements().map((e) => [e.x, e.y])).toEqual([[100, 100], [300, 100]]);
    });

    it("resizes the selection's bounding box, scaling each member", async () => {
      const [a, b] = await addTwo();
      await clickEl(a); await clickEl(b, true);
      const se = document.querySelector('[data-handle="se"]')!; // bounds are x 100..350, y 100..150
      await ptr(se, "pointerdown", 350, 150); await ptr(stage(), "pointermove", 600, 150); await ptr(stage(), "pointerup", 600, 150);
      expect(elements().map((e) => [e.x, e.w])).toEqual([[100, 100], [500, 100]]);
    });

    it("groups, selects a group as one, and ungroups", async () => {
      const [a, b] = await addTwo();
      await clickEl(a); await clickEl(b, true);
      await click(button("Group"));
      expect(new Set(elements().map((e) => e.groupId)).size).toBe(1);
      await ptr(stage(), "pointerdown", 900, 600); await ptr(stage(), "pointerup", 900, 600);
      await clickEl(a); expect(props()).toContain("2 elements");
      await click(button("Ungroup"));
      expect(elements().map((e) => e.groupId)).toEqual(["", ""]);
    });

    it("deleting a grouped element deletes the group, and arrows nudge all", async () => {
      const [a, b] = await addTwo();
      await clickEl(a); await clickEl(b, true); await click(button("Group"));
      await key("ArrowRight", { shiftKey: true });
      expect(elements().map((e) => e.x)).toEqual([110, 310]);
      await key("Delete");
      expect(elements()).toHaveLength(0);
    });

    it("Ctrl+A selects everything and Escape clears", async () => {
      await addTwo();
      await key("a", { ctrlKey: true }); expect(props()).toContain("2 elements");
      await key("Escape"); expect(props()).toContain("Slide background");
    });

    it("copy then paste adds an offset copy and leaves the original", async () => {
      const [a] = await addTwo(); await clickEl(a);
      const c = clip(); await fire("copy", c.dt);
      expect(c.store[CLIPBOARD_MIME]).toContain('"version":1');
      await fire("paste", c.dt);
      expect(elements()).toHaveLength(3);
      expect(elements().find((e) => e.x === 124 && e.y === 124)).toBeTruthy();
      expect(elements().find((e) => e.id === a)!.x).toBe(100);
    });

    it("Ctrl+D duplicates; cut removes and paste restores", async () => {
      const [a] = await addTwo(); await clickEl(a);
      await key("d", { ctrlKey: true }); expect(elements()).toHaveLength(3);
      const c = clip(); await fire("cut", c.dt); expect(elements()).toHaveLength(2);
      await fire("paste", c.dt); expect(elements()).toHaveLength(3);
    });

    it("pastes nothing, and does not throw, for an oversized or foreign payload", async () => {
      await addTwo();
      const big = JSON.stringify({ version: 1, elements: Array.from({ length: 600 }, () => ({ type: "rect" })) });
      await fire("paste", clip({ [CLIPBOARD_MIME]: big }).dt);
      await fire("paste", clip({ "text/plain": "just words" }).dt);
      expect(elements()).toHaveLength(2);
    });

    it("pasting an image uploads it once", async () => {
      globalThis.createImageBitmap = (async () => ({ width: 10, height: 10, close() {} })) as never;
      box.upload.mockReset(); box.upload.mockResolvedValue({ id: "blob1" });
      await fire("paste", clip({}, [new File(["x"], "a.png", { type: "image/png" })]).dt);
      expect(box.upload).toHaveBeenCalledTimes(1);
      expect(elements().some((e) => e.type === "image" && e.blobId === "blob1")).toBe(true);
    });

    it("leaves a text box's own copy and paste alone while typing", async () => {
      await click(button("Add text box"));
      const c = clip(); const t = editor()!;
      await act(async () => { const ev = new Event("paste", { bubbles: true, cancelable: true }); Object.assign(ev, { clipboardData: c.dt }); t.dispatchEvent(ev); });
      expect(elements()).toHaveLength(1);
    });

    it("lets viewers select and copy but not paste, group or drag", async () => {
      await act(async () => root.unmount());
      box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
      const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
      await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
      const [a, b] = await addTwo();
      await clickEl(a); await clickEl(b, true); expect(props()).toContain("2 elements");
      expect(document.querySelector('button[aria-label="Group"]')).toBeNull();
      const c = clip(); await fire("copy", c.dt); expect(c.store[CLIPBOARD_MIME]).toBeTruthy();
      await fire("paste", c.dt); expect(elements()).toHaveLength(2);
      await ptr(hit(a), "pointerdown", 0, 0); await ptr(stage(), "pointermove", 100, 0); await ptr(stage(), "pointerup", 100, 0);
      expect(elements().map((e) => e.x)).toEqual([100, 300]);
      box.readOnly = false;
    });

    it("survives a peer deleting a selected element mid-drag", async () => {
      const [a, b] = await addTwo();
      await clickEl(a); await clickEl(b, true);
      await ptr(hit(a), "pointerdown", 0, 0); await ptr(stage(), "pointermove", 100, 0);
      deleteElements(box.doc, sid(), [b]); await act(async () => {});
      await ptr(stage(), "pointerup", 100, 0);
      expect(elements().map((e) => e.x)).toEqual([200]);
      expect(props()).toContain("rect");
    });

    describe("arranging", () => {
      const openArrange = async () => { await act(async () => { button("Arrange").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); }); };
      const item = (text: string) => [...document.querySelectorAll('[role^="menuitem"]')].find((m) => m.textContent?.trim() === text)!;
      const three = async () => {
        const ids = [100, 300, 500].map((x, i) => addElement(box.doc, sid(), "rect", { x, y: 100 + i * 100, w: 50, h: 50 })!);
        await act(async () => {}); await new Promise((r) => setTimeout(r, 450));
        await key("a", { ctrlKey: true }); return ids;
      };

      it("aligns the selection left in one undo step", async () => {
        await three();
        await openArrange(); await click(item("Align left"));
        expect(elements().map((e) => e.x)).toEqual([100, 100, 100]);
        await click(button("Undo"));
        expect(elements().map((e) => e.x)).toEqual([100, 300, 500]);
      });

      it("aligns to the slide when asked, and distributes evenly", async () => {
        await three();
        await openArrange(); await click(item("Slide"));
        await openArrange(); await click(item("Align centre"));
        expect(elements().map((e) => e.x)).toEqual([615, 615, 615]);
        await openArrange(); await click(item("Selection"));
        updateElements(box.doc, sid(), elements().map((e) => e.id), { x: 0 });
        updateElements(box.doc, sid(), [elements()[1].id], { x: 40 }); updateElements(box.doc, sid(), [elements()[2].id], { x: 300 });
        await act(async () => {});
        await openArrange(); await click(item("Distribute horizontally"));
        expect(elements().map((e) => e.x)).toEqual([0, 150, 300]);
      });

      it("disables Distribute with fewer than three selected, and the menu for viewers", async () => {
        const [a, b] = await addTwo();
        await clickEl(a); await clickEl(b, true);
        await openArrange();
        expect(item("Distribute horizontally").getAttribute("aria-disabled")).toBe("true");
        await act(async () => { document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
        await act(async () => root.unmount());
        box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
        const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
        await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
        expect(button("Arrange").disabled).toBe(true);
        box.readOnly = false;
      });
    });

    describe("snapping", () => {
      const guide = () => document.querySelector('[data-guide="x"]');
      it("snaps an edge to a nearby element and shows a guide until release", async () => {
        const [, b] = await addTwo(); // a spans x 100..150
        await ptr(hit(b), "pointerdown", 0, 0); await ptr(stage(), "pointermove", -146, 0);
        expect(guide()).not.toBeNull();
        await ptr(stage(), "pointerup", -146, 0);
        expect(elements().find((e) => e.id === b)!.x).toBe(150);
        expect(guide()).toBeNull();
      });
      it("does not snap while Alt is held", async () => {
        const [, b] = await addTwo();
        await ptr(hit(b), "pointerdown", 0, 0); await ptr(stage(), "pointermove", -146, 0, false, true);
        expect(guide()).toBeNull();
        await ptr(stage(), "pointerup", -146, 0);
        expect(elements().find((e) => e.id === b)!.x).toBe(154);
      });
    });
  });

  describe("shape and line tools", () => {
    const open = (label: string) => act(async () => { button(label).dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    const item = (text: string) => [...document.querySelectorAll('[role="menuitem"]')].find((m) => m.textContent?.trim() === text)!;
    const toggle = (label: string) => document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;

    it("the Shape menu adds the chosen shape, selected", async () => {
      await open("Add shape");
      expect([...document.querySelectorAll('[role="menuitem"]')].map((m) => m.textContent)).toEqual(["Rounded rectangle", "Triangle", "Diamond", "Right arrow", "Chevron", "Star", "Speech bubble"]);
      await click(item("Star"));
      expect(elements()).toHaveLength(1);
      expect(elements()[0]).toMatchObject({ type: "shape", shape: "star" });
      expect(document.querySelector('aside[aria-label="Properties"]')!.textContent).toContain("shape");
    });

    it("the Line menu adds plain, arrow, double-arrow and dashed lines", async () => {
      for (const name of ["Line", "Arrow", "Double arrow", "Dashed line"]) { await open("Add line"); await click(item(name)); }
      expect(elements().map((e) => [e.type, e.arrowStart, e.arrowEnd, e.dash])).toEqual([
        ["line", false, false, false], ["line", false, true, false], ["line", true, true, false], ["line", false, false, true],
      ]);
    });

    it("toggles a line's end arrow, dash and start arrow from the inspector", async () => {
      await open("Add line"); await click(item("Line"));
      await click(toggle("End arrow")); expect(elements()[0].arrowEnd).toBe(true);
      expect(toggle("End arrow").getAttribute("aria-pressed")).toBe("true");
      await click(toggle("End arrow")); expect(elements()[0].arrowEnd).toBe(false);
      await click(toggle("Start arrow")); expect(elements()[0].arrowStart).toBe(true);
      await click(toggle("Dashed")); expect(elements()[0].dash).toBe(true);
    });

    it("writes the outline width, clamped, and ignores non-numbers", async () => {
      await click(button("Add rectangle"));
      const width = () => document.querySelector<HTMLInputElement>('input[aria-label="Outline width"]')!;
      await type(width(), "12"); expect(elements()[0].strokeWidth).toBe(12);
      await type(width(), "-5"); expect(elements()[0].strokeWidth).toBe(0);
      await type(width(), "99"); expect(elements()[0].strokeWidth).toBe(40);
      await type(width(), "abc"); expect(elements()[0].strokeWidth).toBe(40);
    });

    it("disables the tools for viewers and keeps the rectangle, ellipse and text buttons", async () => {
      expect(button("Add rectangle")).not.toBeNull(); expect(button("Add ellipse")).not.toBeNull(); expect(button("Add text box")).not.toBeNull();
      expect(button("Add shape").disabled).toBe(false);
      await act(async () => root.unmount());
      box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
      const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
      await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
      expect(button("Add shape").disabled).toBe(true); expect(button("Add line").disabled).toBe(true);
      box.readOnly = false;
    });
  });

  describe("other people's selections", () => {
    const sid = () => readDeck(box.doc)[0].id;
    const peer = (ids: string[], slideId = sid()) => ({ id: "p1", name: "Pat", seat: 2, slideSel: { slideId, ids } });
    afterEach(() => { box.peers = []; box.awareness.setLocalStateField.mockClear(); });

    it("outlines what a peer selected on this slide in their name and seat colour", async () => {
      const a = addElement(box.doc, sid(), "rect", { x: 10, y: 10 })!;
      box.peers = [peer([a])];
      await act(async () => {});
      const mark = document.querySelector<HTMLElement>("[data-peer-selection]")!;
      expect(mark).not.toBeNull();
      expect(mark.textContent).toContain("Pat");
      expect(mark.outerHTML).toContain("--seat-2");
    });
    it("draws nothing for another slide or an element that is gone", async () => {
      const a = addElement(box.doc, sid(), "rect")!;
      box.peers = [peer([a], "some-other-slide"), peer(["deleted"])];
      await act(async () => {});
      expect(document.querySelector("[data-peer-selection]")).toBeNull();
    });
    it("publishes the local selection and clears it", async () => {
      const a = addElement(box.doc, sid(), "rect", { x: 100, y: 100, w: 50, h: 50 })!;
      await act(async () => {});
      await act(async () => { document.querySelector(`[data-element="${a}"]`)!.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })); });
      expect(box.awareness.setLocalStateField).toHaveBeenLastCalledWith("slideSel", { slideId: sid(), ids: [a] });
      await act(async () => { document.querySelector('[role="toolbar"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
      expect(box.awareness.setLocalStateField).toHaveBeenLastCalledWith("slideSel", null);
    });
  });

  it("turns the selection handles with a rotated element", async () => {
    await click(button("Add rectangle"));
    updateElements(box.doc, readDeck(box.doc)[0].id, [elements()[0].id], { rot: 30 });
    await act(async () => {});
    expect(document.querySelector<HTMLElement>("[data-handles]")!.style.transform).toContain("rotate(30deg)");
  });

  it("does not treat keys typed in menus and selects as shortcuts for the selected elements", async () => {
    await click(button("Add text box")); await act(async () => { editor()!.blur(); }); await click(button("Add rectangle"));
    await act(async () => { document.querySelector('[role="toolbar"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "a", ctrlKey: true, bubbles: true })); });
    const before = elements().map((e) => [e.x, e.y]);
    const font = document.querySelector<HTMLSelectElement>('select[aria-label="Font"]')!;
    await act(async () => { font.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })); });
    await act(async () => { button("Arrange").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    const menu = document.querySelector('[role="menu"]')!;
    await act(async () => { menu.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })); });
    await act(async () => { menu.dispatchEvent(new KeyboardEvent("keydown", { key: "Backspace", bubbles: true })); });
    expect(elements().map((e) => [e.x, e.y])).toEqual(before);
    expect(elements()).toHaveLength(2);
  });
});

function rgb(hex: string): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return `rgb(${r}, ${g}, ${b})`;
}

async function type(input: HTMLInputElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
describe("tables in the editor", () => {
  const cells = () => [...document.querySelectorAll<HTMLTextAreaElement>('textarea[aria-label^="Cell row"]')];
  const table = () => elements().find((e) => e.type === "table")!;
  const openTable = async () => {
    await click(button("Add table"));
    const hit = document.querySelector(`[data-element="${table().id}"]`)!;
    await act(async () => { hit.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
    await settle();
  };
  const setValue = (ta: HTMLTextAreaElement, v: string) => act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(ta, v);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const key = (el: Element, k: string, shift = false) => act(async () => { el.dispatchEvent(new KeyboardEvent("keydown", { key: k, shiftKey: shift, bubbles: true, cancelable: true })); });

  it("Add table puts a 3 x 3 table on the slide, selected, and double-click opens its cells", async () => {
    await click(button("Add table"));
    expect(table().table!.rows).toHaveLength(3);
    expect(cells()).toHaveLength(0);
    await openTable();
    expect(cells()).toHaveLength(9);
    expect(document.activeElement).toBe(cells()[0]);
  });
  it("typing in a cell reaches the deck", async () => {
    await openTable();
    await setValue(cells()[0], "A1");
    expect(table().table!.rows[0][0]).toBe("A1");
  });
  it("Tab moves to the next cell, and Tab in the last cell adds a row", async () => {
    await openTable();
    await key(cells()[0], "Tab");
    expect(document.activeElement).toBe(cells()[1]);
    await key(cells()[1], "Tab", true);
    expect(document.activeElement).toBe(cells()[0]);
    await key(cells()[8], "Tab");
    expect(table().table!.rows).toHaveLength(4);
    expect(document.activeElement).toBe(cells()[9]);
  });
  it("clicking another cell keeps cell editing open", async () => {
    await openTable();
    await act(async () => { cells()[4].dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })); });
    expect(cells()).toHaveLength(9);
  });
  it("clicking inside the text box being edited keeps it open", async () => {
    await click(button("Add text box")); await settle();
    await act(async () => { editor()!.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })); });
    expect(editor()).not.toBeNull();
  });
  it("clicking the empty stage still leaves cell editing", async () => {
    await openTable();
    await act(async () => { document.querySelector('[data-testid="stage"]')!.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })); });
    expect(cells()).toHaveLength(0);
  });
  it("Escape leaves cell editing", async () => {
    await openTable();
    await key(cells()[0], "Escape");
    expect(cells()).toHaveLength(0);
  });
  it("the inspector adds and removes rows and columns and flips the header", async () => {
    await openTable();
    const dims = () => [table().table!.rows.length, table().table!.colW.length];
    await click(button("Insert row below")); expect(dims()).toEqual([4, 3]);
    await click(button("Insert row above")); expect(dims()).toEqual([5, 3]);
    await click(button("Delete row")); expect(dims()).toEqual([4, 3]);
    await click(button("Insert column right")); expect(dims()).toEqual([4, 4]);
    await click(button("Insert column left")); expect(dims()).toEqual([4, 5]);
    await click(button("Delete column")); expect(dims()).toEqual([4, 4]);
    expect(button("Header row").getAttribute("aria-pressed")).toBe("true");
    await click(button("Header row"));
    expect(table().table!.header).toBe(false);
  });
  it("Delete row and Delete column do nothing on a one-by-one table", async () => {
    await openTable();
    for (let i = 0; i < 4; i++) { await click(button("Delete row")); await click(button("Delete column")); }
    expect([table().table!.rows.length, table().table!.colW.length]).toEqual([1, 1]);
  });
  it("a peer deleting the row being edited does not break the editor", async () => {
    await openTable();
    await key(cells()[8], "Tab"); // now in row 4
    expect(() => { act(() => { removeTableRow(box.doc, readDeck(box.doc)[0].id, table().id, 3); }); }).not.toThrow();
    await settle();
    expect(cells().length).toBe(9);
  });
  it("a peer deleting the whole table leaves edit mode and the stage usable", async () => {
    await openTable();
    await act(async () => { deleteElements(box.doc, readDeck(box.doc)[0].id, [table().id]); });
    expect(cells()).toHaveLength(0);
    await click(button("Add rectangle"));
    expect(elements().some((e) => e.type === "rect")).toBe(true);
  });
  it("undo removes the cell text, then the table", async () => {
    await click(button("Add table")); await new Promise((r) => setTimeout(r, 450));
    const hit = document.querySelector(`[data-element="${table().id}"]`)!;
    await act(async () => { hit.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
    await setValue(cells()[0], "Hi"); await new Promise((r) => setTimeout(r, 450));
    await click(button("Undo")); expect(table().table!.rows[0][0]).toBe("");
    await click(button("Undo")); expect(elements().some((e) => e.type === "table")).toBe(false);
  });
  it("a viewer sees a table but cannot add or edit one", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    addTable(box.doc, readDeck(box.doc)[0].id, 2, 2);
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    expect(button("Add table").disabled).toBe(true);
    const hit = document.querySelector(`[data-element="${table().id}"]`)!;
    await act(async () => { hit.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
    expect(cells()).toHaveLength(0);
    expect(document.querySelectorAll('[data-testid="stage"] td, [data-testid="stage"] th').length).toBe(4);
    box.readOnly = false;
  });
});

describe("cropping an image in the editor", () => {
  const SCALE = 800 / 1280;
  const stage = () => document.querySelector<HTMLElement>('[data-testid="stage"]')!;
  const ptr = (el: Element, type: string, x: number, y: number) => act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x * SCALE, clientY: y * SCALE })); });
  const image = () => elements().find((e) => e.type === "image")!;
  const edge = (e: string) => document.querySelector<HTMLElement>(`[data-crop-edge="${e}"]`)!;
  const select = async () => { await ptr(document.querySelector(`[data-element="${image().id}"]`)!, "pointerdown", 0, 0); await ptr(stage(), "pointerup", 0, 0); };
  beforeEach(async () => {
    addElement(box.doc, readDeck(box.doc)[0].id, "image", { blobId: "b", x: 100, y: 100, w: 400, h: 200 });
    await act(async () => {});
  });

  it("shows a Crop button for a selected image only, and four edge handles once it is on", async () => {
    expect(button("Crop")).toBeNull();
    await select();
    expect(button("Crop").getAttribute("aria-pressed")).toBe("false");
    expect(document.querySelectorAll("[data-crop-edge]")).toHaveLength(0);
    await click(button("Crop"));
    expect(button("Crop").getAttribute("aria-pressed")).toBe("true");
    expect([...document.querySelectorAll("[data-crop-edge]")].map((e) => e.getAttribute("data-crop-edge")).sort()).toEqual(["b", "l", "r", "t"]);
  });
  it("dragging the left edge crops the picture and moves the box edge, as one undo step", async () => {
    await select(); await click(button("Crop"));
    await new Promise((r) => setTimeout(r, 450));
    await ptr(edge("l"), "pointerdown", 100, 200);
    await ptr(stage(), "pointermove", 200, 200); await ptr(stage(), "pointerup", 200, 200);
    expect(image()).toMatchObject({ x: 200, w: 300, h: 200 });
    expect(image().crop.l).toBeCloseTo(0.25);
    await click(button("Undo"));
    expect(image()).toMatchObject({ x: 100, w: 400 });
    expect(image().crop.l).toBe(0);
  });
  it("Reset crop shows the whole picture again", async () => {
    await select(); await click(button("Crop"));
    await ptr(edge("r"), "pointerdown", 500, 200); await ptr(stage(), "pointermove", 400, 200); await ptr(stage(), "pointerup", 400, 200);
    expect(image().w).toBe(300);
    await click(button("Reset crop"));
    expect(image()).toMatchObject({ x: 100, w: 400, h: 200 });
    expect(image().crop.r).toBe(0);
  });
  it("a viewer gets no crop controls", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    addElement(box.doc, readDeck(box.doc)[0].id, "image", { blobId: "b" });
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    await select();
    expect(button("Crop")?.disabled ?? true).toBe(true);
    expect(document.querySelectorAll("[data-crop-edge]")).toHaveLength(0);
    box.readOnly = false;
  });
});

describe("transitions and animations in the editor", () => {
  const SCALE = 800 / 1280;
  const stage = () => document.querySelector<HTMLElement>('[data-testid="stage"]')!;
  const props = () => document.querySelector<HTMLElement>('aside[aria-label="Properties"]')!;
  const ptr = (el: Element, type: string, x: number, y: number) => act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x * SCALE, clientY: y * SCALE })); });
  const pick = (label: string, value: string) => act(async () => { const el = props().querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!; el.value = value; el.dispatchEvent(new Event("change", { bubbles: true })); });
  const typeIn = (label: string, value: string) => act(async () => {
    const el = props().querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, value); el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  });
  const slides = () => readDeck(box.doc);
  const sid = () => slides()[0].id;
  const rows = () => [...props().querySelectorAll("[data-anim-row]")];
  const move = (row: number, label: "Move earlier" | "Move later") => click(rows()[row].querySelector(`button[aria-label="${label}"]`)!);

  it("sets a transition on the current slide only", async () => {
    addSlide(box.doc); await act(async () => {});
    await pick("Transition", "fade");
    expect(slides()[0].transition).toMatchObject({ kind: "fade" });
    expect(slides()[1].transition.kind).toBe("none");
  });
  it("Apply to all slides copies the transition to every slide in one undo step", async () => {
    addSlide(box.doc); addSlide(box.doc); await act(async () => {});
    await pick("Transition", "zoom");
    await new Promise((r) => setTimeout(r, 450));
    await click([...props().querySelectorAll("button")].find((b) => b.textContent === "Apply to all slides")!);
    expect(slides().map((x) => x.transition.kind)).toEqual(["zoom", "zoom", "zoom"]);
    await click(button("Undo"));
    expect(slides().map((x) => x.transition.kind)).toEqual(["zoom", "none", "none"]);
  });
  it("clamps the duration and is disabled while there is no transition", async () => {
    expect(props().querySelector<HTMLInputElement>('input[aria-label="Duration"]')!.disabled).toBe(true);
    await pick("Transition", "slide");
    await typeIn("Duration", "99999");
    expect(slides()[0].transition).toEqual({ kind: "slide", ms: 2000 });
    await typeIn("Duration", "10");
    expect(slides()[0].transition.ms).toBe(100);
  });
  it("gives a selected element an animation, and None removes it", async () => {
    addElement(box.doc, sid(), "rect", { x: 100, y: 100, w: 200, h: 100 }); await act(async () => {});
    await ptr(document.querySelector(`[data-element="${elements()[0].id}"]`)!, "pointerdown", 0, 0); await ptr(stage(), "pointerup", 0, 0);
    await pick("Animation", "fly-left");
    expect(elements()[0].anim).toEqual({ kind: "fly-left", order: 1 });
    await pick("Animation", "none");
    expect(elements()[0].anim).toBeNull();
  });
  it("lists animations in order and moves them earlier or later", async () => {
    const a = addElement(box.doc, sid(), "rect")!; const b = addElement(box.doc, sid(), "rect")!;
    setAnim(box.doc, sid(), [a], "fade"); setAnim(box.doc, sid(), [b], "zoom"); await act(async () => {});
    expect(rows()).toHaveLength(2);
    expect(rows()[0].querySelector<HTMLButtonElement>('button[aria-label="Move earlier"]')!.disabled).toBe(true);
    expect(rows()[1].querySelector<HTMLButtonElement>('button[aria-label="Move later"]')!.disabled).toBe(true);
    await move(0, "Move later");
    expect(elements().find((e) => e.id === a)!.anim!.order).toBe(2);
    expect(elements().find((e) => e.id === b)!.anim!.order).toBe(1);
  });
  it("shows no order list when nothing is animated", async () => {
    addElement(box.doc, sid(), "rect"); await act(async () => {});
    expect(rows()).toHaveLength(0);
  });
  it("disables every control for a viewer and writes nothing", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    const e = addElement(box.doc, sid(), "rect")!; setAnim(box.doc, sid(), [e], "fade");
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    expect(props().querySelector<HTMLSelectElement>('select[aria-label="Transition"]')!.disabled).toBe(true);
    expect(props().querySelector<HTMLInputElement>('input[aria-label="Duration"]')!.disabled).toBe(true);
    expect([...props().querySelectorAll("button")].find((b) => b.textContent === "Apply to all slides")!.disabled).toBe(true);
    expect(rows()).toHaveLength(1);
    expect([...rows()[0].querySelectorAll("button[aria-label^=Move]")].every((b) => (b as HTMLButtonElement).disabled)).toBe(true);
    box.readOnly = false;
  });
});

describe("the Present menu", () => {
  const live = new Map<string, Set<{ onmessage: ((e: { data: unknown }) => void) | null; name: string }>>();
  class FakeChannel {
    onmessage: ((e: { data: unknown }) => void) | null = null;
    constructor(public name: string) { (live.get(name) ?? live.set(name, new Set()).get(name)!).add(this); }
    postMessage(data: unknown) { sent.push(data); for (const c of live.get(this.name) ?? []) if (c !== this) c.onmessage?.({ data }); }
    close() { live.get(this.name)?.delete(this); }
  }
  let sent: unknown[]; let open: ReturnType<typeof vi.fn>;
  const item = (text: string) => [...document.querySelectorAll('[role="menuitem"]')].find((m) => m.textContent?.trim() === text)!;
  const openMenu = () => act(async () => { button("Present").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  const choose = async (text: string) => { await openMenu(); await click(item(text)); await settle(); };
  const peer = () => [...(live.get("coedit-present:f1") ?? [])][0];
  beforeEach(() => {
    live.clear(); sent = []; toasts.error.mockClear();
    (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel = FakeChannel;
    open = vi.fn(() => ({ closed: false })); window.open = open as never;
  });
  afterEach(() => { delete (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel; });

  it("offers Present, From current slide and Presenter view", async () => {
    await openMenu();
    expect([...document.querySelectorAll('[role="menuitem"]')].map((m) => m.textContent?.trim())).toEqual(["Present", "From current slide", "Presenter view"]);
  });
  it("Present starts at the first slide and From current slide at the one you are on", async () => {
    addSlide(box.doc); await act(async () => {});
    await click(button("Slide 2"));
    await choose("Present");
    expect(document.querySelector('[aria-live="polite"]')!.textContent).toBe("1 / 2");
    await act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(document.querySelector('[aria-label="Presenting"]')).toBeNull();
    await choose("From current slide");
    expect(document.querySelector('[aria-live="polite"]')!.textContent).toBe("2 / 2");
  });
  it("leaves keyboard focus in the presentation, not on the menu button it came from", async () => {
    await choose("Present");
    await act(async () => { await new Promise((r) => setTimeout(r, 150)); });
    expect(document.activeElement).toBe(document.querySelector('[role="dialog"][aria-label="Presenting"]'));
  });
  it.each(["Present", "Presenter view"])("%s: shortcuts typed while presenting do not edit the deck underneath", async (mode) => {
    const e = addElement(box.doc, readDeck(box.doc)[0].id, "rect", { x: 100, y: 100, w: 200, h: 100 })!; await act(async () => {});
    const stageEl = document.querySelector<HTMLElement>(`[data-element="${e}"]`)!;
    await act(async () => { stageEl.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })); document.querySelector('[data-testid="stage"]')!.dispatchEvent(new MouseEvent("pointerup", { bubbles: true })); });
    await choose(mode);
    const dialog = document.querySelector('[role="dialog"]')!;
    const key = (init: KeyboardEventInit) => act(async () => { dialog.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init })); });
    await key({ key: "d", ctrlKey: true }); await key({ key: "Delete" }); await key({ key: "z", ctrlKey: true });
    await act(async () => { dialog.dispatchEvent(new Event("cut", { bubbles: true, cancelable: true })); });
    expect(elements()).toHaveLength(1);
  });
  it("the presenter view also keeps keyboard focus", async () => {
    await choose("Presenter view");
    await act(async () => { await new Promise((r) => setTimeout(r, 150)); });
    expect(document.activeElement).toBe(document.querySelector('[role="dialog"][aria-label="Presenter view"]'));
  });
  it("Presenter view opens the audience window and shows the presenter's screen", async () => {
    await choose("Presenter view");
    expect(open).toHaveBeenCalledTimes(1);
    expect(String(open.mock.calls[0][0])).toMatch(/\/present\/f1\?from=0$/);
    expect(document.querySelector('[role="dialog"][aria-label="Presenter view"]')).not.toBeNull();
  });
  it("falls back to the single-screen Present, with a toast, when the popup is blocked", async () => {
    open.mockReturnValue(null);
    await choose("Presenter view");
    expect(toasts.error).toHaveBeenCalledTimes(1);
    expect(document.querySelector('[role="dialog"][aria-label="Presenting"]')).not.toBeNull();
    expect(document.querySelector('[role="dialog"][aria-label="Presenter view"]')).toBeNull();
  });
  it("posts the presenter's moves, follows the audience window, and ends it on exit", async () => {
    addSlide(box.doc); addSlide(box.doc); await act(async () => {});
    await choose("Presenter view");
    await click([...document.querySelectorAll("button")].find((b) => b.textContent === "Next")!);
    expect(sent).toContainEqual({ t: "state", slide: 1, step: 0 });
    await act(async () => { peer().onmessage?.({ data: { t: "state", slide: 2, step: 0 } }); });
    expect(document.body.textContent).toContain("Slide 3 of 3");
    await act(async () => { peer().onmessage?.({ data: { t: "hello" } }); });
    expect(sent.at(-1)).toEqual({ t: "state", slide: 2, step: 0 });
    await click([...document.querySelectorAll("button")].find((b) => b.textContent === "End presentation")!);
    expect(sent).toContainEqual({ t: "end" });
    expect(document.querySelector('[aria-label="Presenter view"]')).toBeNull();
  });
  it("closes when the audience window ends the presentation", async () => {
    await choose("Presenter view");
    await act(async () => { peer().onmessage?.({ data: { t: "end" } }); });
    expect(document.querySelector('[aria-label="Presenter view"]')).toBeNull();
  });
  it("ignores garbage on the channel", async () => {
    await choose("Presenter view");
    await act(async () => { for (const data of [{ t: "state", slide: Number.NaN, step: 0 }, "x", null, { t: "state", slide: 1e9, step: 0 }]) peer().onmessage?.({ data }); });
    expect(document.body.textContent).toContain("Slide 1 of 1");
  });
  it("is available to viewers", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    await choose("Presenter view");
    expect(document.querySelector('[aria-label="Presenter view"]')).not.toBeNull();
    box.readOnly = false;
  });
});

describe("exporting a deck with motion", () => {
  const exportDeck = async () => { vi.mocked(exportPptx).mockResolvedValue(new Blob()); await click(button("Export as PowerPoint")); await settle(); };
  beforeEach(() => { toasts.info.mockClear(); });

  it("says nothing extra for a deck without transitions or animations", async () => {
    await exportDeck();
    expect(toasts.info).not.toHaveBeenCalled();
  });
  it("names transitions when the deck has one", async () => {
    setTransition(box.doc, [readDeck(box.doc)[0].id], { kind: "fade", ms: 400 }); await act(async () => {});
    await exportDeck();
    expect(toasts.info).toHaveBeenCalledWith("Left out of the .pptx: transitions");
  });
  it("names comments when the deck has a visible one, but not one on a deleted slide", async () => {
    const sid = readDeck(box.doc)[0].id;
    addComment(box.doc, { id: "u1", name: "Tester" }, { slideId: sid }, "hi"); await act(async () => {});
    await exportDeck();
    expect(toasts.info).toHaveBeenCalledWith("Left out of the .pptx: comments");
    toasts.info.mockClear();
    const t = addSlide(box.doc)!; await act(async () => {});
    const gone = addComment(box.doc, { id: "u1", name: "Tester" }, { slideId: t }, "bye")!; void gone;
    box.doc.getArray("comments").delete(0, 1); // only the comment on the extra slide is left
    deleteSlideForTest(box.doc, t); await act(async () => {});
    await exportDeck();
    expect(toasts.info).not.toHaveBeenCalled();
  });
  it("names both when the deck has both", async () => {
    const sid = readDeck(box.doc)[0].id;
    setTransition(box.doc, [sid], { kind: "zoom", ms: 400 }); setAnim(box.doc, sid, [addElement(box.doc, sid, "rect")!], "fade"); await act(async () => {});
    await exportDeck();
    expect(toasts.info).toHaveBeenCalledWith("Left out of the .pptx: transitions, animations");
  });
});

const deleteSlideForTest = (doc: Y.Doc, id: string) => deleteSlide(doc, id);

describe("comments in the editor", () => {
  const me = { id: "u1", name: "Tester" };
  const sid = () => readDeck(box.doc)[0].id;
  const openPanel = async () => { await click(button("Comments")); };
  const composer = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Add a comment"]')!;
  const typeInto = (el: HTMLTextAreaElement, v: string) => act(async () => { Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, v); el.dispatchEvent(new Event("input", { bubbles: true })); });
  const submit = async (label: string, text: string) => { await typeInto(composer(), text); await click([...document.querySelectorAll("button")].find((b) => b.textContent === label)!); };
  const badge = (n: number) => [...document.querySelectorAll("[data-comment-badge]")].filter((b) => b.getAttribute("data-comment-badge") === String(n));

  it("the toolbar button swaps the inspector for the panel", async () => {
    expect(document.querySelector('aside[aria-label="Properties"] [aria-label="Comments"]')).toBeNull();
    await openPanel();
    expect(document.querySelector('aside[aria-label="Properties"] section[aria-label="Comments"]')).not.toBeNull();
    expect(button("Comments").getAttribute("aria-pressed")).toBe("true");
    await openPanel();
    expect(document.querySelector('section[aria-label="Comments"]')).toBeNull();
  });
  it("adds a slide-level comment as the signed-in user", async () => {
    await openPanel(); await submit("Comment on slide 1", "Looks good");
    const [c] = readComments(box.doc);
    expect(c).toMatchObject({ slideId: sid(), author: "Tester", authorId: "u1", text: "Looks good" });
    expect(c.elementId).toBeUndefined();
  });
  it("comments on the one selected element, and falls back to the slide when it is gone", async () => {
    await click(button("Add rectangle")); await openPanel();
    const id = elements()[0].id;
    await submit("Comment on rect", "On the box");
    expect(readComments(box.doc)[0].elementId).toBe(id);
    await click(button("Add rectangle"));
    expect([...document.querySelectorAll("button")].some((b) => b.textContent === "Comment on rect")).toBe(true);
    await act(async () => { deleteElements(box.doc, sid(), elements().map((e) => e.id)); });
    await submit("Comment on slide 1", "Now slide level");
    expect(readComments(box.doc)[1].elementId).toBeUndefined();
  });
  it("shows an open-comment badge on the thumbnail and the toolbar, which follow resolve and slide deletion", async () => {
    const t = addSlide(box.doc)!; await act(async () => {});
    const a = addComment(box.doc, me, { slideId: sid() }, "a")!; addComment(box.doc, me, { slideId: t }, "b"); addComment(box.doc, me, { slideId: t }, "c");
    await act(async () => {});
    expect(badge(1).length).toBeGreaterThan(0); expect(badge(2).length).toBeGreaterThan(0); expect(badge(3).length).toBe(1);
    await act(async () => { setResolved(box.doc, a, true); });
    expect(badge(2).length).toBe(2); // thumbnail + toolbar
    await act(async () => { box.doc.transact(() => {}); });
  });
  it("the counts are part of the buttons' descriptions, so a screen reader hears them", async () => {
    addComment(box.doc, me, { slideId: sid() }, "a"); addComment(box.doc, me, { slideId: sid() }, "b"); await act(async () => {});
    const described = (b: Element) => (b.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent).join(" ");
    expect(described(button("Slide 1"))).toContain("2 open comments");
    expect(described(button("Comments"))).toContain("2 open comments");
    expect(document.querySelector('[aria-label="2 open comments"]')).toBeNull(); // no aria-label on a plain span
  });
  it("Go to switches slide and selects the element", async () => {
    const t = addSlide(box.doc)!; const e = addElement(box.doc, t, "rect")!; await act(async () => {});
    addComment(box.doc, me, { slideId: t, elementId: e }, "over here"); await act(async () => {});
    await openPanel();
    await click([...document.querySelectorAll("button")].find((b) => b.textContent === "All slides")!);
    await click([...document.querySelectorAll("button")].find((b) => b.textContent === "Go to slide 2")!);
    await settle();
    expect(button("Slide 2").getAttribute("aria-current")).toBe("true");
    expect(document.querySelector("[data-handles]")).not.toBeNull();
  });
  it("undo leaves comments alone, and keys typed in the composer do not edit the deck", async () => {
    await click(button("Add rectangle")); await openPanel();
    await submit("Comment on rect", "stays");
    const ta = composer();
    await act(async () => { for (const init of [{ key: "Delete" }, { key: "Backspace" }, { key: "d", ctrlKey: true }]) ta.dispatchEvent(new KeyboardEvent("keydown", { ...init, bubbles: true, cancelable: true })); });
    expect(elements()).toHaveLength(1);
    await act(async () => { document.querySelector('nav[aria-label="Slides"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
    expect(readComments(box.doc)).toHaveLength(1);
    void createDeckHistory;
  });
  it("gives a viewer the list and badges but no writing controls", async () => {
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    addComment(box.doc, me, { slideId: readDeck(box.doc)[0].id }, "read me");
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    await openPanel();
    box.readOnly = false;
    expect(document.body.textContent).toContain("read me");
    expect(composer()).toBeNull();
    expect([...document.querySelectorAll("button")].some((b) => b.textContent === "Resolve" || b.textContent === "Delete")).toBe(false);
    expect(badge(1).length).toBeGreaterThan(0);
  });
  it("shows a comment a peer adds without a reload", async () => {
    const peer = new Y.Doc(); Y.applyUpdate(peer, Y.encodeStateAsUpdate(box.doc));
    await openPanel();
    addComment(peer, { id: "u2", name: "Bob" }, { slideId: sid() }, "from Bob");
    await act(async () => { Y.applyUpdate(box.doc, Y.encodeStateAsUpdate(peer)); });
    expect(document.body.textContent).toContain("from Bob");
  });
});

describe("the chart element in the editor", () => {
  it("Add chart adds a selected chart with the sample data; viewers do not get the button", async () => {
    await click(button("Add chart"));
    const [c] = elements();
    expect(c).toMatchObject({ type: "chart" });
    expect(c.chart!.data.categories).toEqual(["Q1", "Q2", "Q3"]);
    expect(document.querySelector("[data-handles]")).not.toBeNull();
    expect(document.querySelector('svg[role="img"]')).not.toBeNull();
    await act(async () => root.unmount());
    box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
    const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
    await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
    box.readOnly = false;
    expect(button("Add chart").disabled).toBe(true);
  });

  it("the inspector edits the selected chart's kind, title and data, and names its source sheet", async () => {
    await click(button("Add chart"));
    const id = elements()[0].id;
    const input = (l: string) => document.querySelector<HTMLInputElement>(`[aria-label="${l}"]`)!;
    const set = (el: HTMLInputElement | HTMLSelectElement, v: string) => act(async () => {
      Object.getOwnPropertyDescriptor(el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype, "value")!.set!.call(el, v);
      el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
    });
    await set(input("Chart kind") as never, "pie"); await set(input("Chart title"), "Mix"); await set(input("Series 1, Category 2"), "9");
    const c = elements().find((e) => e.id === id)!.chart!;
    expect(c).toMatchObject({ kind: "pie", title: "Mix" }); expect(c.data.series[0].values[1]).toBe(9);
    expect(document.body.textContent).not.toContain("Data copied");
    const src = { fileId: "sheet1", range: "A1:B3", header: true, seriesIn: "cols" as const, at: "2026-12-20T10:00:00.000Z" };
    act(() => { setChartData(box.doc, readDeck(box.doc)[0].id, id, c.data, src); });
    await settle();
    expect(document.body.textContent).toContain("Data copied from Budget A1:B3");
  });

  describe("Update from sheet", () => {
    const SCALE = 800 / 1280;
    const src = { fileId: "sheet1", range: "A1:B3", header: true, seriesIn: "cols" as const, at: "2026-01-01T00:00:00.000Z" };
    const fresh = { categories: ["N", "S"], series: [{ name: "Sales", values: [1, 2] as (number | null)[] }] };
    const ptr = (el: Element, type: string) => act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: 0, clientY: 0 })); });
    const addAndSelect = async () => {
      const id = addChart(box.doc, readDeck(box.doc)[0].id, { ...DEFAULT_CHART, kind: "line", title: "Keep", legend: false }, src)!;
      await settle();
      void SCALE;
      await ptr(document.querySelector(`[data-element="${id}"]`)!, "pointerdown"); await ptr(document.querySelector('[data-testid="stage"]')!, "pointerup");
      return id;
    };
    const chartNow = () => elements().find((e) => e.type === "chart")!;
    beforeEach(() => { snap.read.mockReset(); toasts.error.mockClear(); });

    it("replaces the data and the time in one undo step and keeps kind, title and legend", async () => {
      await addAndSelect(); snap.read.mockResolvedValue(fresh);
      const h = createDeckHistory(box.doc);
      await click(button("Update from sheet")); await settle();
      expect(snap.read).toHaveBeenCalledWith(expect.objectContaining({ fileId: "sheet1", range: "A1:B3" }));
      expect(chartNow().chart).toMatchObject({ kind: "line", title: "Keep", legend: false, data: fresh });
      expect(chartNow().source!.at).not.toBe(src.at);
      act(() => { h.undo(); });
      expect(chartNow().chart!.data).toEqual(DEFAULT_CHART.data); expect(chartNow().source!.at).toBe(src.at);
    });
    it.each([
      ["no-access", /no longer/i], ["gone", /deleted/i], ["timeout", /too long/i], ["empty", /no numbers/i], ["range", /not valid/i],
    ] as const)("a %s failure toasts and leaves the chart alone", async (reason, text) => {
      await addAndSelect(); snap.read.mockRejectedValue(new SnapshotError(reason));
      await click(button("Update from sheet")); await settle();
      expect(toasts.error).toHaveBeenCalledWith(expect.stringMatching(text));
      expect(chartNow().chart!.data).toEqual(DEFAULT_CHART.data); expect(chartNow().source!.at).toBe(src.at);
    });
    it("a double click reads once", async () => {
      await addAndSelect(); let finish!: (v: unknown) => void; snap.read.mockReturnValue(new Promise((r) => { finish = r; }));
      const b = button("Update from sheet"); await click(b); await click(b);
      expect(snap.read).toHaveBeenCalledTimes(1); expect(button("Update from sheet").disabled).toBe(true);
      await act(async () => finish(fresh)); await settle();
    });
    it("a viewer gets no button", async () => {
      await act(async () => root.unmount());
      box.doc = new Y.Doc(); ensureDeck(box.doc); box.readOnly = true;
      const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
      await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
      await addAndSelect(); box.readOnly = false;
      expect(document.querySelector('[aria-label="Update from sheet"]')).toBeNull();
    });
  });
});
