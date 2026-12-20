/**
 * The link between the presenter's window and the audience window (spec: "Presenter view sync", option 1): two copies of the app on one
 * origin, each with its own Y.Doc, joined by a BroadcastChannel. It carries only where the presentation is; the deck comes from each
 * window's own session. Every message is validated before use, since any tab on the origin can post to the channel.
 */
export type PresentMessage = { t: "state"; slide: number; step: number } | { t: "hello" } | { t: "end" };

const MAX_INDEX = 100_000;
const index = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= MAX_INDEX;

export function parseMessage(raw: unknown): PresentMessage | null {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  const o = raw as Record<string, unknown>;
  if (o.t === "hello" || o.t === "end") return { t: o.t };
  if (o.t === "state" && index(o.slide) && index(o.step)) return { t: "state", slide: o.slide, step: o.step };
  return null;
}

export interface PresentChannel { post: (m: PresentMessage) => void; close: () => void }

export function openPresentChannel(fileId: string, onMessage: (m: PresentMessage) => void): PresentChannel {
  if (typeof BroadcastChannel === "undefined") return { post() {}, close() {} };
  const ch = new BroadcastChannel(`coedit-present:${fileId}`);
  ch.onmessage = (ev: MessageEvent) => { const m = parseMessage(ev.data); if (m) onMessage(m); };
  return { post: (m) => ch.postMessage(m), close: () => { ch.onmessage = null; ch.close(); } };
}
