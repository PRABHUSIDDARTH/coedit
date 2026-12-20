// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { entranceKeyframes, transitionKeyframes, type Anim, type Transition } from "@/lib/slide-motion";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideElement, type SlideSnapshot } from "@/lib/slides";
import { Present } from "./present";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const el = (id: string, anim: Anim | null = null, z = 0): SlideElement => ({ ...DEFAULTS, id, type: "rect", text: "", z, anim });
const slide = (id: string, elements: SlideElement[], transition: Transition = { kind: "none", ms: 400 }): SlideSnapshot => ({ id, bg: "#ffffff", notes: "", layout: "blank", transition, elements });
const theme = getTheme("classic");

let root: Root; let animate: ReturnType<typeof vi.fn>; let reduced = false;
const shown = () => [...document.querySelectorAll("[data-present-element]")].map((n) => n.getAttribute("data-present-element"));
const counter = () => document.querySelector('[aria-live="polite"]')!.textContent;
const key = (k: string) => act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });
const mount = async (slides: SlideSnapshot[], extra: Partial<Parameters<typeof Present>[0]> = {}) => {
  const onExit = vi.fn();
  await act(async () => root.render(createElement(Present, { slides, theme, start: 0, onExit, ...extra })));
  return onExit;
};

beforeEach(() => {
  reduced = false;
  animate = vi.fn(() => ({}));
  (Element.prototype as unknown as { animate: unknown }).animate = animate;
  window.matchMedia = ((q: string) => ({ matches: reduced && q.includes("reduce"), addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
  const host = document.createElement("div"); document.body.append(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; delete (Element.prototype as unknown as { animate?: unknown }).animate; });

const two = () => [
  slide("s1", [el("a", { kind: "fade", order: 1 }, 0), el("b", { kind: "zoom", order: 2 }, 1), el("plain", null, 2)]),
  slide("s2", [el("c", { kind: "fly-left", order: 1 })], { kind: "slide", ms: 600 }),
];

describe("Present: animations and transitions", () => {
  it("shows animated elements one click at a time, animating each as it appears", async () => {
    await mount(two());
    expect(shown()).toEqual(["plain"]);
    await key("ArrowRight");
    expect(shown().sort()).toEqual(["a", "plain"]);
    expect(animate).toHaveBeenCalledTimes(1);
    expect(animate).toHaveBeenLastCalledWith(entranceKeyframes("fade"), expect.objectContaining({ duration: 400 }));
    await key("ArrowRight");
    expect(shown().sort()).toEqual(["a", "b", "plain"]);
    expect(animate).toHaveBeenLastCalledWith(entranceKeyframes("zoom"), expect.anything());
  });
  it("plays the incoming slide's transition when moving to it, with its duration", async () => {
    await mount(two());
    await key("ArrowRight"); await key("ArrowRight"); animate.mockClear();
    await key("ArrowRight");
    expect(counter()).toBe("2 / 2");
    expect(animate).toHaveBeenCalledTimes(1);
    expect(animate).toHaveBeenCalledWith(transitionKeyframes("slide"), expect.objectContaining({ duration: 600 }));
    expect(shown()).toEqual([]); // c has not played yet
  });
  it("going back shows the previous slide fully revealed and plays nothing", async () => {
    await mount(two(), { start: 1 });
    animate.mockClear();
    await key("ArrowLeft");
    expect(counter()).toBe("1 / 2");
    expect(shown().sort()).toEqual(["a", "b", "plain"]);
    expect(animate).not.toHaveBeenCalled();
    await key("ArrowLeft"); await key("ArrowLeft"); await key("ArrowLeft"); await key("ArrowLeft");
    expect(counter()).toBe("1 / 2");
    expect(shown()).toEqual(["plain"]);
  });
  it("appear and a none transition call animate zero times", async () => {
    await mount([slide("s1", [el("a", { kind: "appear", order: 1 })]), slide("s2", [])]);
    await key("ArrowRight"); expect(shown()).toEqual(["a"]);
    await key("ArrowRight"); expect(counter()).toBe("2 / 2");
    expect(animate).not.toHaveBeenCalled();
  });
  it("Home and End jump without animating, End showing everything", async () => {
    await mount(two());
    await key("End");
    expect(counter()).toBe("2 / 2"); expect(shown()).toEqual(["c"]);
    await key("Home");
    expect(counter()).toBe("1 / 2"); expect(shown()).toEqual(["plain"]);
    expect(animate).not.toHaveBeenCalled();
  });
  it("with reduced motion everything shows at once, nothing animates, and one click changes slide", async () => {
    reduced = true;
    await mount(two());
    expect(shown().sort()).toEqual(["a", "b", "plain"]);
    await key("ArrowRight");
    expect(counter()).toBe("2 / 2");
    expect(shown()).toEqual(["c"]);
    expect(animate).not.toHaveBeenCalled();
  });
  it("does not throw where the Web Animations API is missing", async () => {
    delete (Element.prototype as unknown as { animate?: unknown }).animate;
    await mount(two());
    await key("ArrowRight"); await key("ArrowRight"); await key("ArrowRight");
    expect(counter()).toBe("2 / 2");
  });
  it("clamps when the deck changes underneath: a slide deleted, or an animation removed", async () => {
    const onExit = await mount(two(), { start: 1 });
    await mount([slide("s1", [el("a", { kind: "fade", order: 1 }), el("b", { kind: "zoom", order: 2 })])], { onExit });
    expect(counter()).toBe("1 / 1");
    await key("ArrowRight"); await key("ArrowRight"); await key("ArrowRight");
    expect(shown().sort()).toEqual(["a", "b"]);
    await mount([slide("s1", [el("a", { kind: "fade", order: 1 }), el("b")])], { onExit }); // b is no longer animated
    expect(shown().sort()).toEqual(["a", "b"]);
    await key("ArrowLeft"); await key("Escape");
    expect(onExit).toHaveBeenCalled();
  });
  it("asks for full screen on a click when it is not full screen yet", async () => {
    const full = vi.fn(() => Promise.resolve());
    await mount(two());
    document.querySelector<HTMLElement>('[role="dialog"]')!.requestFullscreen = full;
    await act(async () => { document.querySelector('[role="dialog"]')!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    expect(full).toHaveBeenCalledTimes(1);
  });
  it("is controlled when given a state, and reports changes without changing itself", async () => {
    const onState = vi.fn();
    await mount(two(), { state: { slide: 0, step: 1 }, onState });
    expect(shown().sort()).toEqual(["a", "plain"]);
    await key("ArrowRight");
    expect(onState).toHaveBeenCalledWith({ slide: 0, step: 2 });
    expect(shown().sort()).toEqual(["a", "plain"]);
  });
});
