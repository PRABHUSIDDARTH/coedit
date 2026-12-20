// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { advance, retreat, type Anim } from "@/lib/slide-motion";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideElement, type SlideSnapshot } from "@/lib/slides";
import { PresenterView } from "./presenter-view";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const el = (id: string, anim: Anim | null = null): SlideElement => ({ ...DEFAULTS, id, type: "rect", text: "", z: 0, anim });
const slide = (id: string, notes: string, elements: SlideElement[] = []): SlideSnapshot => ({ id, bg: "#ffffff", notes, layout: "blank", transition: { kind: "none", ms: 400 }, elements });
const deck = [slide("s1", "Say <b>hello</b>", [el("a", { kind: "fade", order: 1 })]), slide("s2", "Second notes"), slide("s3", "")];
const theme = getTheme("classic");

let root: Root;
const text = () => document.body.textContent ?? "";
const btn = (label: string) => [...document.querySelectorAll("button")].find((b) => b.textContent?.includes(label) || b.getAttribute("aria-label") === label)!;
const mount = async (state = { slide: 0, step: 0 }) => {
  const onState = vi.fn(), onExit = vi.fn();
  await act(async () => root.render(createElement(PresenterView, { slides: deck, theme, state, onState, onExit })));
  return { onState, onExit };
};
beforeEach(() => { const host = document.createElement("div"); document.body.append(host); root = createRoot(host); });
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; vi.useRealTimers(); });

describe("PresenterView", () => {
  it("shows the slide count, the notes as text, and the next slide", async () => {
    await mount();
    expect(text()).toContain("Slide 1 of 3");
    expect(text()).toContain("Say <b>hello</b>"); // text, never HTML
    expect(document.querySelector('[aria-label="Speaker notes"] b')).toBeNull();
    expect(document.querySelector('[data-testid="next-slide"]')).not.toBeNull();
  });
  it("says so on the last slide", async () => {
    await mount({ slide: 2, step: 0 });
    expect(text()).toContain("Slide 3 of 3");
    expect(text()).toContain("End of slides");
    expect(document.querySelector('[data-testid="next-slide"]')).toBeNull();
  });
  it("shows what the audience sees: an animation that has not played is not in the current slide", async () => {
    await mount();
    expect(document.querySelectorAll('[data-testid="current-slide"] [data-present-element]')).toHaveLength(0);
    await mount({ slide: 0, step: 1 });
    expect(document.querySelectorAll('[data-testid="current-slide"] [data-present-element]')).toHaveLength(1);
  });
  it("Next, Previous and the arrow keys report the next state", async () => {
    const { onState } = await mount();
    await act(async () => btn("Next").click());
    expect(onState).toHaveBeenLastCalledWith(advance(deck, { slide: 0, step: 0 }));
    await act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true })); });
    expect(onState).toHaveBeenLastCalledWith(retreat(deck, { slide: 0, step: 0 }));
    await act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); });
    expect(onState).toHaveBeenLastCalledWith({ slide: 0, step: 1 });
  });
  it("Escape and the End button leave", async () => {
    const { onExit } = await mount();
    await act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    await act(async () => btn("End presentation").click());
    expect(onExit).toHaveBeenCalledTimes(2);
  });
  it("counts up from when it opened and resets", async () => {
    vi.useFakeTimers();
    await mount();
    expect(text()).toContain("00:00");
    await act(async () => { vi.advanceTimersByTime(65_000); });
    expect(text()).toContain("01:05");
    await act(async () => btn("Reset timer").click());
    expect(text()).toContain("00:00");
  });
  it("Enter or Space on one of its buttons does not also move the slides", async () => {
    const { onState } = await mount();
    for (const k of ["Enter", " "]) await act(async () => { btn("Previous").dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });
    expect(onState).not.toHaveBeenCalled();
  });
  it("with reduced motion every element shows at once and Next changes slide", async () => {
    window.matchMedia = ((q: string) => ({ matches: q.includes("reduce"), addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    const { onState } = await mount();
    expect(document.querySelectorAll('[data-testid="current-slide"] [data-present-element]')).toHaveLength(1);
    await act(async () => btn("Next").click());
    expect(onState).toHaveBeenLastCalledWith({ slide: 1, step: 0 });
  });
  it("clamps a state that is out of range", async () => {
    await mount({ slide: 99, step: 99 });
    expect(text()).toContain("Slide 3 of 3");
  });
});
