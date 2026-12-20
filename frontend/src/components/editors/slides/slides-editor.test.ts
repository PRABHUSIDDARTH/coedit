// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { addSlide, ensureDeck, readDeck, readTheme, TEXT_PLACEHOLDER, updateElements } from "@/lib/slides";
import { getTheme } from "@/lib/slide-themes";

const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc, readOnly: false }));
vi.mock("@/lib/collab/session", () => ({
  useCollab: () => ({ session: { fileId: "f1", doc: box.doc, provider: undefined, readOnly: box.readOnly }, synced: true, status: "connected", error: null }),
}));
vi.mock("@/lib/collab/awareness", () => ({ usePeers: () => [] }));
vi.mock("@/api/auth", () => ({ useMe: () => ({ data: { id: "u1", display_name: "Tester" } }) }));
vi.mock("@/api/workspaces", () => ({ useUpload: () => ({ isPending: false, mutateAsync: vi.fn() }), downloadUrl: () => "" }));
vi.mock("@/hooks/use-page-meta", () => ({ usePageMeta: () => {} }));
vi.mock("@/lib/pptx", () => ({ exportPptx: vi.fn() }));
vi.mock("./fonts", () => ({ slideFontsClass: "" })); // next/font runs only in the Next build

import SlidesEditor from "./slides-editor";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
window.matchMedia ??= (() => ({ matches: true, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
Element.prototype.setPointerCapture ??= () => {};

let root: Root;
beforeEach(async () => {
  box.doc = new Y.Doc();
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(createElement(SlidesEditor, { file: { id: "f1", name: "Deck", kind: "slides" } as never, workspaceId: "w1" })));
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

const button = (label: string) => document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const editor = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Edit text"]');
const elements = () => readDeck(box.doc)[0].elements;
const click = (el: Element) => act(async () => { el.dispatchEvent(new MouseEvent("click", { bubbles: true })); });

describe("slides editor", () => {
  it("a new text box opens for editing with its placeholder selected, so typing replaces it", async () => {
    await click(button("Add text box"));
    const t = editor()!;
    expect(document.activeElement).toBe(t);
    expect(t.value).toBe(TEXT_PLACEHOLDER);
    expect([t.selectionStart, t.selectionEnd]).toEqual([0, TEXT_PLACEHOLDER.length]);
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
    const first = editor()!;
    first.value = "Agenda";
    await act(async () => { first.blur(); });
    expect(editor()).toBeNull();
    expect(elements()[0].text).toBe("Agenda");

    const hit = document.querySelector(`[data-element="${elements()[0].id}"]`)!;
    await act(async () => { hit.dispatchEvent(new MouseEvent("dblclick", { bubbles: true })); });
    const t = editor()!;
    expect(t).not.toBeNull();
    expect(document.activeElement).toBe(t);
    expect([t.selectionStart, t.selectionEnd]).toEqual([6, 6]);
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
    await click(button("Add text box"));
    editor()!.value = "Hello";
    const stageBox = document.querySelector('[data-testid="stage"]')!.parentElement!;
    await act(async () => { stageBox.dispatchEvent(new Event("pointerdown", { bubbles: true })); });
    expect(editor()).toBeNull();
    expect(elements()[0].text).toBe("Hello");
  });

  it("keeps typed text when switching slides while editing", async () => {
    await act(async () => { button("New slide").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
    await click([...document.querySelectorAll('[role="menuitem"]')].find((m) => m.textContent === "Blank")!);
    await click(button("Slide 1"));
    await click(button("Add text box"));
    editor()!.value = "On slide one";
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