/**
 * Slide transitions and element entrance animations (docs/superpowers/specs/2026-12-20-slides-v2-design.md, goals 14 and 15).
 * Pure code: the deck stores plain `transition` and `anim` objects, read through the allowlists here, and Present applies the
 * maths below. Stored values are never trusted: kinds are allowlisted, numbers clamped, and playback order is derived by ranking.
 */

export type TransitionKind = "none" | "fade" | "slide" | "zoom";
export const TRANSITION_KINDS: TransitionKind[] = ["none", "fade", "slide", "zoom"];
export interface Transition { kind: TransitionKind; ms: number }
export const NO_TRANSITION: Transition = { kind: "none", ms: 400 };
export const MOTION_MS = { min: 100, max: 2000, default: 400 };

export type AnimKind = "appear" | "fade" | "fly-left" | "fly-right" | "fly-up" | "zoom";
export const ANIM_KINDS: AnimKind[] = ["appear", "fade", "fly-left", "fly-right", "fly-up", "zoom"];
export interface Anim { kind: AnimKind; order: number }
const MAX_ORDER = 1000;

// Own properties of a plain object only: a hostile peer could send an array, a string or a "__proto__" key.
function plain(raw: unknown): Record<string, unknown> | null {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw) ? (raw as Record<string, unknown>) : null;
}
const own = (o: Record<string, unknown>, k: string): unknown => (Object.hasOwn(o, k) ? o[k] : undefined);

export function cleanTransition(raw: unknown): Transition {
  const o = plain(raw);
  const kind = o ? own(o, "kind") : undefined;
  if (!o || !TRANSITION_KINDS.includes(kind as TransitionKind)) return NO_TRANSITION;
  const ms = own(o, "ms");
  return { kind: kind as TransitionKind, ms: typeof ms === "number" && Number.isFinite(ms) ? Math.round(Math.min(MOTION_MS.max, Math.max(MOTION_MS.min, ms))) : MOTION_MS.default };
}

export function cleanAnim(raw: unknown): Anim | null {
  const o = plain(raw);
  const kind = o ? own(o, "kind") : undefined;
  if (!o || !ANIM_KINDS.includes(kind as AnimKind)) return null;
  const order = own(o, "order");
  return { kind: kind as AnimKind, order: typeof order === "number" && Number.isFinite(order) ? Math.round(Math.min(MAX_ORDER, Math.max(0, order))) : 0 };
}

interface Animated { id: string; z: number; anim?: Anim | null }

/** Ids of the animated elements in playback order: ranked by (order, z, id), so equal, missing or odd orders still give one total order. */
export function animSteps(elements: Animated[]): string[] {
  return elements
    .filter((e): e is Animated & { anim: Anim } => !!e.anim)
    .sort((a, b) => a.anim.order - b.anim.order || a.z - b.z || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
    .map((e) => e.id);
}

/** Where a presentation is: a slide index and how many of that slide's animations have played. */
export interface PlayState { slide: number; step: number }
type Playable = { elements: Animated[] }[];

const toInt = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? Math.trunc(v) : 0);
const count = (s: Playable[number]) => animSteps(s.elements).length;

export function clampState(slides: Playable, s: PlayState): PlayState {
  if (slides.length === 0) return { slide: 0, step: 0 };
  const slide = Math.min(slides.length - 1, Math.max(0, toInt(s.slide)));
  return { slide, step: Math.min(count(slides[slide]), Math.max(0, toInt(s.step))) };
}

/** One click forward: the next animation, else the next slide; stays put on the last slide once everything has played. */
export function advance(slides: Playable, from: PlayState): PlayState {
  const s = clampState(slides, from);
  if (slides.length === 0) return s;
  if (s.step < count(slides[s.slide])) return { slide: s.slide, step: s.step + 1 };
  return s.slide < slides.length - 1 ? { slide: s.slide + 1, step: 0 } : s;
}

/** One step back: un-play an animation, else the previous slide with all its animations shown; stays put at the start. */
export function retreat(slides: Playable, from: PlayState): PlayState {
  const s = clampState(slides, from);
  if (s.step > 0) return { slide: s.slide, step: s.step - 1 };
  return s.slide > 0 ? { slide: s.slide - 1, step: count(slides[s.slide - 1]) } : s;
}

/** Animated elements that have not played yet at `step` (rank is 1-based). */
export function hiddenIds(elements: Animated[], step: number): Set<string> {
  return new Set(animSteps(elements).filter((_, i) => i + 1 > step));
}

const REST = { opacity: 1, transform: "none" };

export function entranceKeyframes(kind: AnimKind): Keyframe[] {
  switch (kind) {
    case "fade": return [{ opacity: 0 }, { opacity: 1 }];
    case "fly-left": return [{ opacity: 0, transform: "translateX(-120px)" }, REST];
    case "fly-right": return [{ opacity: 0, transform: "translateX(120px)" }, REST];
    case "fly-up": return [{ opacity: 0, transform: "translateY(80px)" }, REST];
    case "zoom": return [{ opacity: 0, transform: "scale(0.8)" }, REST];
    default: return [];
  }
}

export function transitionKeyframes(kind: TransitionKind): Keyframe[] {
  switch (kind) {
    case "fade": return [{ opacity: 0 }, { opacity: 1 }];
    case "slide": return [{ opacity: 0, transform: "translateX(12%)" }, REST];
    case "zoom": return [{ opacity: 0, transform: "scale(0.92)" }, REST];
    default: return [];
  }
}

/** What a .pptx export leaves out of this deck (the spec exports neither), for the toast after the download. */
export function leftOutOfPptx(slides: { transition: Transition; elements: { anim?: Anim | null }[] }[], commentCount = 0): string[] {
  const out: string[] = [];
  if (slides.some((s) => s.transition.kind !== "none")) out.push("transitions");
  if (slides.some((s) => s.elements.some((e) => e.anim))) out.push("animations");
  if (commentCount > 0) out.push("comments");
  return out;
}

export const prefersReducedMotion = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Under reduced motion there are no animations to click through: the slides with every `anim` removed. */
export function withoutAnimations<T extends { elements: { anim?: Anim | null }[] }>(slides: T[]): T[] {
  return slides.map((s) => ({ ...s, elements: s.elements.map((e) => ({ ...e, anim: null })) }));
}
