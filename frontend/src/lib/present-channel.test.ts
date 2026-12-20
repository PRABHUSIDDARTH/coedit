import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openPresentChannel, parseMessage } from "./present-channel";

// A same-process BroadcastChannel: every instance of a name hears the others, never itself.
const live = new Map<string, Set<FakeChannel>>();
class FakeChannel {
  onmessage: ((e: { data: unknown }) => void) | null = null;
  constructor(public name: string) { (live.get(name) ?? live.set(name, new Set()).get(name)!).add(this); }
  postMessage(data: unknown) { for (const c of live.get(this.name) ?? []) if (c !== this) c.onmessage?.({ data }); }
  close() { live.get(this.name)?.delete(this); }
}

describe("parseMessage", () => {
  it("accepts the three shapes", () => {
    expect(parseMessage({ t: "hello" })).toEqual({ t: "hello" });
    expect(parseMessage({ t: "end" })).toEqual({ t: "end" });
    expect(parseMessage({ t: "state", slide: 2, step: 1 })).toEqual({ t: "state", slide: 2, step: 1 });
  });
  it("keeps only the known fields", () => {
    expect(parseMessage({ t: "state", slide: 0, step: 0, evil: "<script>" })).toEqual({ t: "state", slide: 0, step: 0 });
    expect(parseMessage({ t: "hello", extra: 1 })).toEqual({ t: "hello" });
  });
  it("rejects everything else", () => {
    const bad = [
      { t: "state", slide: Number.NaN, step: 0 }, { t: "state", slide: -1, step: 0 }, { t: "state", slide: 1.5, step: 0 }, { t: "state", slide: 1e9, step: 0 },
      { t: "state", slide: "1", step: 0 }, { t: "state", slide: 0 }, { t: "go" }, { t: "constructor" }, [], null, undefined, "hello", 7,
    ];
    for (const b of bad) expect(parseMessage(b)).toBeNull();
  });
});

describe("openPresentChannel", () => {
  beforeEach(() => { live.clear(); (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel = FakeChannel; });
  afterEach(() => { delete (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel; });

  it("delivers to the other window of the same file, not to itself, and not to another file", () => {
    const a = vi.fn(), b = vi.fn(), other = vi.fn();
    const ca = openPresentChannel("f1", a), cb = openPresentChannel("f1", b); openPresentChannel("f2", other);
    ca.post({ t: "state", slide: 3, step: 1 });
    expect(b).toHaveBeenCalledWith({ t: "state", slide: 3, step: 1 });
    expect(a).not.toHaveBeenCalled(); expect(other).not.toHaveBeenCalled();
    cb.post({ t: "hello" });
    expect(a).toHaveBeenCalledWith({ t: "hello" });
  });
  it("drops a message the parser rejects", () => {
    const got = vi.fn();
    openPresentChannel("f1", got);
    const raw = new FakeChannel("coedit-present:f1");
    raw.postMessage({ t: "state", slide: Number.NaN, step: 0 }); raw.postMessage("junk"); raw.postMessage({ t: "end" });
    expect(got).toHaveBeenCalledTimes(1); expect(got).toHaveBeenCalledWith({ t: "end" });
  });
  it("stops delivering after close", () => {
    const got = vi.fn();
    const c = openPresentChannel("f1", got);
    c.close();
    new FakeChannel("coedit-present:f1").postMessage({ t: "end" });
    expect(got).not.toHaveBeenCalled();
  });
  it("is a no-op channel where BroadcastChannel does not exist", () => {
    delete (globalThis as { BroadcastChannel?: unknown }).BroadcastChannel;
    const c = openPresentChannel("f1", vi.fn());
    expect(() => { c.post({ t: "end" }); c.close(); }).not.toThrow();
  });
});
