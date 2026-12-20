import { describe, expect, it } from "vitest";
import { peersFrom } from "./awareness";

const fake = (states: Record<number, unknown>, me = 1) => ({ clientID: me, getStates: () => new Map(Object.entries(states).map(([k, v]) => [Number(k), v])) }) as never;

describe("peersFrom", () => {
  it("reads other people's slide selections defensively", () => {
    const peers = peersFrom(fake({
      1: { user: { id: "me", name: "Me" } },
      2: { user: { id: "a", name: "A" }, slideSel: { slideId: "s1", ids: ["x", "y"] } },
      3: { user: { id: "b", name: "B" }, slideSel: "nonsense" },
      4: { user: { id: "c", name: "C" }, slideSel: { slideId: "s1", ids: Array.from({ length: 3000 }, (_, i) => `e${i}`) } },
      5: { user: { id: "d", name: "D" }, slideSel: { slideId: 5, ids: [1, "ok", null] } },
    }));
    expect(peers.map((p) => p.id)).toEqual(["a", "b", "c", "d"]); // never the local client
    expect(peers[0].slideSel).toEqual({ slideId: "s1", ids: ["x", "y"] });
    expect(peers[1].slideSel).toBeUndefined();
    expect(peers[2].slideSel!.ids).toHaveLength(500);
    expect(peers[3].slideSel).toBeUndefined();
  });
});
