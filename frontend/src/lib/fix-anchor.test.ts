import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { captureAnchor, reanchor, wordMatches } from "./fix-anchor";

const shared = JSON.parse(readFileSync(new URL("../../../backend/tests/fixtures/match_cases.json", import.meta.url), "utf8")) as { cases: { name: string; text: string; part: string; starts: number[] }[] };

describe("wordMatches agrees with the server on the shared cases", () => {
  it.each(shared.cases)("$name", ({ text, part, starts }) => {
    expect(wordMatches(text, part)).toEqual(starts);
  });
});

describe("reanchor", () => {
  const at = (text: string, part: string, occurrence = 0) => {
    const start = wordMatches(text, part)[occurrence];
    return { start, anchor: captureAnchor(text, start, start + part.length) };
  };
  const SENT = "The gate is open. Please close teh gate. We saw teh end of it.";

  it("follows the words when text is typed before them", () => {
    const { anchor } = at(SENT, "teh", 1);
    const now = `Note from the other window. ${SENT}`;
    expect(reanchor(now, "teh", anchor)).toEqual({ ok: true, start: wordMatches(now, "teh")[1] });
  });

  it("picks the same one of two identical words by what surrounds it", () => {
    for (const k of [0, 1]) {
      const { anchor } = at(SENT, "teh", k);
      const now = `Hello. ${SENT} Bye.`;
      expect(reanchor(now, "teh", anchor)).toEqual({ ok: true, start: wordMatches(now, "teh")[k] });
    }
  });

  it("still finds it when only one side next to it changed", () => {
    const { anchor } = at("We recieve the notes on Fridays.", "recieve");
    expect(reanchor("We recieve all of the notes on Fridays.", "recieve", anchor)).toEqual({ ok: true, start: 3 });
  });

  it("refuses as gone when the words are no longer there, even inside another word", () => {
    const { anchor } = at("They are here.", "are");
    expect(reanchor("The spare key is here.", "are", anchor)).toEqual({ ok: false, why: "gone" });
    expect(reanchor("", "are", anchor)).toEqual({ ok: false, why: "gone" });
  });

  it("refuses as unclear when the surroundings are gone: it may not be the same words", () => {
    const { anchor } = at("We recieve the notes on Fridays.", "recieve");
    expect(reanchor("Completely new sentence about how to recieve a parcel today.", "recieve", anchor)).toEqual({ ok: false, why: "unclear" });
  });

  it("refuses as unclear when two places fit equally well", () => {
    const line = "Please close teh gate behind you.";
    const { anchor } = at(line, "teh");
    expect(reanchor(`${line} ${line}`.replace(/ $/, ""), "teh", { before: anchor.before.slice(-8), after: anchor.after.slice(0, 8) })).toEqual({ ok: false, why: "unclear" });
  });
});
