import { describe, expect, it } from "vitest";
import type { AskResult, Citation } from "@/api/rag";
import { emptySession, sessionReducer, type Session } from "./ask-session";

const citation = (file_id: string): Citation => ({ file_id, file_name: file_id, chunk_id: `c-${file_id}`, chunk: 0, kind: "doc", locator: "block 1", quote: "words" });
const result = (over: Partial<AskResult> = {}): AskResult => ({
  found: true, answer: "secret answer", reason: null, provider: "anthropic", model: "m", demo: false, citations: [citation("f1")], notes: [], ...over,
});
const answered = (s: Session, r = result()) => sessionReducer(s, { type: "answered", turn: { question: "q", result: r } });
const files = (s: Session, ids: string[]) => sessionReducer(s, { type: "files", ids });

describe("what the panel keeps", () => {
  const two = answered(answered(files(emptySession, ["f1", "f2"])));

  it("keeps answers while nothing is lost", () => {
    expect(files(two, ["f1", "f2", "f3"]).turns).toHaveLength(2);
  });

  it("clears them when any file of the workspace disappears, cited or not", () => {
    // the answer may rest on a file that was sent to the model and not cited
    expect(files(two, ["f1"]).turns).toEqual([]);
    expect(files(two, ["f2"]).turns).toEqual([]);
  });

  it("clears them when a cited file disappears before the file list had shown it", () => {
    const s = answered(files(emptySession, []), result({ citations: [citation("new")] }));
    expect(files(s, ["other"]).turns).toEqual([]);
  });

  it("also watches files that a note names", () => {
    const noted = result({ citations: [], notes: [{ file_id: "n1", file_name: "N", note: "document truncated" }] });
    expect(files(answered(files(emptySession, []), noted), []).turns).toEqual([]);
  });

  it.each([401, 403, 404])("clears them when a question is refused with %i", (status) => {
    const s = sessionReducer(two, { type: "failed", status, message: "no" });
    expect(s.turns).toEqual([]);
    expect(s.error).toBe("no");
  });

  it.each([409, 429, 502, 0])("keeps them for an error that says nothing about access (%i)", (status) => {
    expect(sessionReducer(two, { type: "failed", status, message: "later" }).turns).toHaveLength(2);
  });

  it("drops earlier answers when the server says access changed", () => {
    const refusal = result({ found: false, answer: "not found in this workspace", reason: "access_changed", citations: [] });
    expect(answered(two, refusal).turns.map((t) => t.result.answer)).toEqual(["not found in this workspace"]);
  });
});
