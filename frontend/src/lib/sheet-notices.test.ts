// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { publishStructureNote, readStructureNotes, useStructureNotices } from "./sheet-notices";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
type States = Map<number, Record<string, unknown>>;
const states = (o: Record<number, Record<string, unknown>>): States => new Map(Object.entries(o).map(([k, v]) => [Number(k), v]));
const peer = (name: string, structure?: unknown) => ({ user: { id: name, name }, ...(structure === undefined ? {} : { structure }) });

it("publishes a note with a number that grows on every call", () => {
  const set = vi.fn();
  publishStructureNote({ setAwarenessField: set }, "inserted 2 rows above row 7");
  publishStructureNote({ setAwarenessField: set }, "deleted column C");
  expect(set).toHaveBeenCalledTimes(2);
  const [a, b] = set.mock.calls.map((c) => c[1] as { n: number; text: string });
  expect(set.mock.calls[0][0]).toBe("structure");
  expect(a.text).toBe("inserted 2 rows above row 7");
  expect(b.n).toBeGreaterThan(a.n);
  expect(() => publishStructureNote(undefined, "x")).not.toThrow();
  expect(publishStructureNote({ setAwarenessField: set }, "y".repeat(5000))).toBeUndefined();
  expect((set.mock.calls[2][1] as { text: string }).text).toHaveLength(200);
});

it("a client seen for the first time is recorded, not announced; a changed number is announced once", () => {
  const seen = new Map<number, number>();
  expect(readStructureNotes(states({ 1: peer("Me"), 2: peer("Ana", { n: 5, text: "old note" }), 3: peer("Bo") }), 1, seen)).toEqual([]);
  expect(readStructureNotes(states({ 1: peer("Me"), 2: peer("Ana", { n: 5, text: "old note" }), 3: peer("Bo") }), 1, seen)).toEqual([]);
  const next = states({ 1: peer("Me"), 2: peer("Ana", { n: 6, text: "inserted 1 row above row 2" }), 3: peer("Bo", { n: 1, text: "deleted column C" }) });
  expect(readStructureNotes(next, 1, seen)).toEqual([{ who: "Ana", text: "inserted 1 row above row 2" }, { who: "Bo", text: "deleted column C" }]);
  expect(readStructureNotes(next, 1, seen)).toEqual([]);
});

it("never announces this client's own note", () => {
  const seen = new Map<number, number>();
  readStructureNotes(states({ 1: peer("Me") }), 1, seen);
  expect(readStructureNotes(states({ 1: peer("Me", { n: 9, text: "mine" }) }), 1, seen)).toEqual([]);
});

it("forgets a client that left, so a reused id starts fresh", () => {
  const seen = new Map<number, number>();
  readStructureNotes(states({ 1: peer("Me"), 2: peer("Ana", { n: 5, text: "a" }) }), 1, seen);
  readStructureNotes(states({ 1: peer("Me") }), 1, seen);
  expect(seen.has(2)).toBe(false);
  expect(readStructureNotes(states({ 1: peer("Me"), 2: peer("Cy", { n: 5, text: "b" }) }), 1, seen)).toEqual([]);
});

it("reads hostile awareness data without throwing and cuts what it shows", () => {
  const seen = new Map<number, number>();
  readStructureNotes(states({ 1: peer("Me"), 2: peer("A"), 3: peer("B"), 4: peer("C"), 5: peer("D"), 6: peer("E"), 7: {} , 8: peer("G") }), 1, seen);
  const out = readStructureNotes(states({
    1: peer("Me"),
    2: peer("A", "just a string"),
    3: peer("B", { n: "7", text: "wrong n type" }),
    4: peer("C", { n: NaN, text: "nan" }),
    5: peer("D", { n: 1, text: 42 }),
    6: peer("E", { n: 1, text: "x".repeat(100_000) }),
    7: { structure: { n: 1, text: "no user" } },
    8: { user: { name: 5 }, structure: { n: 1, text: "name not a string" } },
  }), 1, seen);
  expect(out.map((o) => o.who)).toEqual(["E", "Someone", "Someone"]);
  for (const o of out) { expect(o.text.length).toBeLessThanOrEqual(200); expect(o.who.length).toBeLessThanOrEqual(80); }
  expect(() => readStructureNotes(states({ 2: { user: null, structure: null }, 3: { structure: [] } }), 1, seen)).not.toThrow();
  expect(() => readStructureNotes(states({ 2: JSON.parse('{"user":{"name":"P"},"structure":{"__proto__":{"n":1},"n":2,"text":"p"}}') }), 1, seen)).not.toThrow();
});

let root: Root | undefined;
afterEach(async () => { if (root) await act(async () => root!.unmount()); root = undefined; });

function fakeAwareness(initial: States) {
  const handlers = new Set<() => void>();
  const a = { clientID: 1, states: initial, getStates() { return this.states; }, on: (_: string, f: () => void) => handlers.add(f), off: (_: string, f: () => void) => handlers.delete(f) };
  return { a, change: (s: States) => { a.states = s; handlers.forEach((f) => f()); }, handlers };
}

it("the hook announces each new note once and stops listening on unmount", async () => {
  const fa = fakeAwareness(states({ 1: peer("Me"), 2: peer("Ana", { n: 1, text: "before" }) }));
  const got: string[] = [];
  const Probe = () => { useStructureNotices({ awareness: fa.a } as never, (who, text) => got.push(`${who} ${text}`)); return null; };
  const host = document.createElement("div");
  root = createRoot(host);
  await act(async () => root!.render(createElement(Probe)));
  expect(got).toEqual([]);
  await act(async () => fa.change(states({ 1: peer("Me"), 2: peer("Ana", { n: 2, text: "inserted 1 row above row 3" }) })));
  await act(async () => fa.change(states({ 1: peer("Me"), 2: peer("Ana", { n: 2, text: "inserted 1 row above row 3" }), 3: peer("Bo") })));
  expect(got).toEqual(["Ana inserted 1 row above row 3"]);
  expect(fa.handlers.size).toBe(1);
  await act(async () => root!.unmount());
  root = undefined;
  expect(fa.handlers.size).toBe(0);
});
