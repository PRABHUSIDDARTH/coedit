import { describe, expect, it } from "vitest";
import {
  advance, animSteps, cleanAnim, cleanTransition, clampState, entranceKeyframes, hiddenIds, leftOutOfPptx, NO_TRANSITION, retreat, transitionKeyframes,
  type Anim, type AnimKind, type TransitionKind,
} from "./slide-motion";

type El = { id: string; z: number; anim?: Anim | null };
const el = (id: string, z: number, order?: number, kind: AnimKind = "fade"): El => ({ id, z, anim: order === undefined ? null : { kind, order } });
const deck = () => [
  { elements: [el("a", 0, 1), el("b", 1, 2), el("c", 2)] },
  { elements: [el("d", 0)] },
  { elements: [el("e", 0, 1)] },
];

describe("cleanTransition", () => {
  it("clamps the duration and keeps a known kind", () => {
    expect(cleanTransition({ kind: "fade", ms: 99999 })).toEqual({ kind: "fade", ms: 2000 });
    expect(cleanTransition({ kind: "zoom", ms: -5 })).toEqual({ kind: "zoom", ms: 100 });
    expect(cleanTransition({ kind: "slide", ms: Number.NaN })).toEqual({ kind: "slide", ms: 400 });
    expect(cleanTransition({ kind: "slide", ms: "300" })).toEqual({ kind: "slide", ms: 400 });
    expect(cleanTransition({ kind: "slide", ms: 350.6 })).toEqual({ kind: "slide", ms: 351 });
  });
  it("reads anything else as no transition", () => {
    for (const bad of [{ kind: "spin", ms: 300 }, undefined, null, [], "fade", 5, JSON.parse('{"__proto__":{"kind":"fade"}}')]) expect(cleanTransition(bad)).toEqual(NO_TRANSITION);
  });
});

describe("cleanAnim", () => {
  it("allows the known kinds and bounds the order", () => {
    expect(cleanAnim({ kind: "fly-left", order: 3 })).toEqual({ kind: "fly-left", order: 3 });
    expect(cleanAnim({ kind: "fade", order: Number.NaN })).toEqual({ kind: "fade", order: 0 });
    expect(cleanAnim({ kind: "fade", order: -4 })).toEqual({ kind: "fade", order: 0 });
    expect(cleanAnim({ kind: "fade", order: 2.6 })).toEqual({ kind: "fade", order: 3 });
    expect(cleanAnim({ kind: "fade", order: 1e12 })).toEqual({ kind: "fade", order: 1000 });
    expect(cleanAnim({ kind: "fade", order: "2" })).toEqual({ kind: "fade", order: 0 });
  });
  it("rejects anything else", () => {
    for (const bad of [{ kind: "spin", order: 1 }, undefined, null, [], "fade", JSON.parse('{"__proto__":{"kind":"fade"}}')]) expect(cleanAnim(bad)).toBeNull();
  });
});

describe("animSteps", () => {
  it("ranks by order, then z, then id, and skips elements without an animation", () => {
    const els = [el("z", 5, 2), el("b", 1, 2), el("a", 1, 2), el("x", 0), el("first", 9, 1)];
    expect(animSteps(els)).toEqual(["first", "a", "b", "z"]);
  });
  it("gives every id once whatever the gaps", () => {
    expect(animSteps([el("p", 0, 7), el("q", 1, 900), el("r", 2, 0)])).toEqual(["r", "p", "q"]);
  });
});

describe("advance and retreat", () => {
  it("walks forward step by step and stops on the last slide", () => {
    let s = { slide: 0, step: 0 }; const seen = [];
    for (let i = 0; i < 6; i++) { s = advance(deck(), s); seen.push(s); }
    expect(seen).toEqual([{ slide: 0, step: 1 }, { slide: 0, step: 2 }, { slide: 1, step: 0 }, { slide: 2, step: 0 }, { slide: 2, step: 1 }, { slide: 2, step: 1 }]);
  });
  it("walks back and shows the previous slide fully revealed", () => {
    let s = { slide: 2, step: 1 }; const seen = [];
    for (let i = 0; i < 6; i++) { s = retreat(deck(), s); seen.push(s); }
    expect(seen).toEqual([{ slide: 2, step: 0 }, { slide: 1, step: 0 }, { slide: 0, step: 2 }, { slide: 0, step: 1 }, { slide: 0, step: 0 }, { slide: 0, step: 0 }]);
  });
});

describe("clampState", () => {
  it("clamps a step past the last animation and a slide past the end", () => {
    expect(clampState(deck(), { slide: 0, step: 9 })).toEqual({ slide: 0, step: 2 });
    expect(clampState(deck(), { slide: 9, step: 0 })).toEqual({ slide: 2, step: 0 });
    expect(clampState(deck(), { slide: 1, step: 3 })).toEqual({ slide: 1, step: 0 });
  });
  it("copes with NaN, negatives, fractions and an empty deck", () => {
    expect(clampState(deck(), { slide: Number.NaN, step: -2 })).toEqual({ slide: 0, step: 0 });
    expect(clampState(deck(), { slide: 1.9, step: 0.5 })).toEqual({ slide: 1, step: 0 });
    expect(clampState([], { slide: 3, step: 3 })).toEqual({ slide: 0, step: 0 });
  });
});

describe("hiddenIds", () => {
  it("hides the animated elements that have not played yet", () => {
    const els = [el("a", 0, 1), el("b", 1, 2), el("c", 2)];
    expect([...hiddenIds(els, 0)].sort()).toEqual(["a", "b"]);
    expect([...hiddenIds(els, 1)]).toEqual(["b"]);
    expect([...hiddenIds(els, 2)]).toEqual([]);
  });
});

describe("keyframes", () => {
  it("appear and none have none", () => {
    expect(entranceKeyframes("appear")).toEqual([]);
    expect(transitionKeyframes("none")).toEqual([]);
  });
  it("every other kind starts invisible and ends at rest", () => {
    const kinds: AnimKind[] = ["fade", "fly-left", "fly-right", "fly-up", "zoom"];
    for (const k of kinds) { const f = entranceKeyframes(k); expect(f.length).toBeGreaterThanOrEqual(2); expect(f[0].opacity).toBe(0); expect(f[f.length - 1]).toMatchObject({ opacity: 1 }); }
    for (const k of ["fade", "slide", "zoom"] as TransitionKind[]) { const f = transitionKeyframes(k); expect(f[0].opacity).toBe(0); expect(f[f.length - 1]).toMatchObject({ opacity: 1 }); }
    expect(entranceKeyframes("fly-left")[0].transform).toContain("translateX(-");
  });
});

describe("leftOutOfPptx and comments", () => {
  const withMotion = [{ transition: { kind: "fade" as const, ms: 400 }, elements: [{ anim: { kind: "fade" as const, order: 1 } }] }];
  it("names comments last, only when there are some", () => {
    expect(leftOutOfPptx(withMotion, 2)).toEqual(["transitions", "animations", "comments"]);
    expect(leftOutOfPptx(withMotion)).toEqual(["transitions", "animations"]);
    expect(leftOutOfPptx([{ transition: { kind: "none" as const, ms: 400 }, elements: [] }], 1)).toEqual(["comments"]);
  });
});
