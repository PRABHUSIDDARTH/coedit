// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { addSlide, ensureDeck } from "@/lib/slides";

const box = vi.hoisted(() => ({ doc: null as unknown as Y.Doc, synced: true, error: null as string | null }));
vi.mock("@/lib/collab/session", () => ({ useCollab: () => ({ session: box.doc ? { fileId: "f1", doc: box.doc, provider: {}, readOnly: true } : null, synced: box.synced, status: "connected", error: box.error }) }));
vi.mock("@/api/workspaces", () => ({ downloadUrl: () => "" }));
vi.mock("./fonts", () => ({ slideFontsClass: "" }));
import { AudienceWindow } from "./audience-window";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const live = new Set<FakeChannel>(); const sent: unknown[] = [];
class FakeChannel {
  onmessage: ((e: { data: unknown }) => void) | null = null;
  constructor(public name: string) { live.add(this); }
  postMessage(data: unknown) { sent.push(data); }
  close() { live.delete(this); }
}
let root: Root; let close: ReturnType<typeof vi.fn>;
const counter = () => document.querySelector('[aria-live="polite"]')?.textContent;
const hear = (data: unknown) => act(async () => { [...live][0].onmessage?.({ data }); });
const mount = async (from = 0) => { await act(async () => root.render(createElement(AudienceWindow, { fileId: "f1", from }))); };

beforeEach(() => {
  box.doc = new Y.Doc(); ensureDeck(box.doc); addSlide(box.doc); addSlide(box.doc);
  box.synced = true; box.error = null; sent.length = 0; live.clear();
  (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel = FakeChannel;
  close = vi.fn(); window.close = close as never;
  const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; delete (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel; });

describe("AudienceWindow", () => {
  it("asks the presenter where things are, and follows what it is told", async () => {
    await mount();
    expect(sent).toContainEqual({ t: "hello" });
    expect(counter()).toBe("1 / 3");
    await hear({ t: "state", slide: 2, step: 0 });
    expect(counter()).toBe("3 / 3");
  });
  it("starts at the slide it was opened on", async () => {
    await mount(1);
    expect(counter()).toBe("2 / 3");
  });
  it("clamps a state beyond the deck and ignores garbage", async () => {
    await mount();
    await hear({ t: "state", slide: 99, step: 99 });
    expect(counter()).toBe("3 / 3");
    await hear({ t: "state", slide: Number.NaN, step: 0 }); await hear("junk");
    expect(counter()).toBe("3 / 3");
  });
  it("closes when the presenter ends the presentation", async () => {
    await mount();
    await hear({ t: "end" });
    expect(close).toHaveBeenCalled();
  });
  it("tells the presenter where it clicked to", async () => {
    await mount();
    await act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); });
    expect(sent).toContainEqual({ t: "state", slide: 1, step: 0 });
  });
  it("waits for the deck, and says so when it cannot open", async () => {
    box.synced = false; await mount();
    expect(document.body.textContent).toContain("Opening the presentation");
    box.synced = true; box.error = "nope"; await mount();
    expect(document.body.textContent).toContain("didn't open");
  });
});
