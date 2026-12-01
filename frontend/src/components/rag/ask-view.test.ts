import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { AskResult } from "@/api/rag";
import { citationHref } from "@/api/rag";
import { Exchange } from "./ask-view";

const found: AskResult = {
  found: true, answer: "12 March.", reason: null, provider: "anthropic", model: "m1", demo: false,
  notes: [],
  citations: [{ file_id: "f1", file_name: "Launch notes", chunk_id: "c1", chunk: 2, kind: "doc", locator: "block 3", quote: "launch date is 12 March" }],
};

const render = (result: AskResult) => renderToStaticMarkup(createElement(Exchange, { question: "When?", result }));

describe("workspace question panel", () => {
  it("shows the answer with a link to each cited file, its chunk and the quote", () => {
    const html = render(found);
    expect(html).toContain("12 March.");
    expect(html).toContain('href="/app/doc/f1"');
    expect(html).toContain("Launch notes");
    expect(html).toContain("chunk 2");
    expect(html).toContain("block 3");
    expect(html).toContain("launch date is 12 March");
  });

  it("renders model and document text as plain text: no markup, images or links of theirs", () => {
    const hostile = '<img src="https://attacker.invalid/x"> ![y](https://attacker.invalid/y) [z](javascript:alert(1))';
    const html = render({ ...found, answer: hostile, citations: [{ ...found.citations[0], file_name: hostile, quote: hostile }] });
    expect(html).not.toContain("<img");
    expect([...html.matchAll(/href="([^"]*)"/g)].map((m) => m[1])).toEqual(["/app/doc/f1"]);
    expect(html).toContain("&lt;img");
  });

  it("says which documents were truncated, on answers and refusals", () => {
    const notes = [{ file_id: "f9", file_name: "Huge <b>log</b>", note: "document truncated" }];
    for (const r of [{ ...found, notes }, { ...found, notes, found: false, citations: [] }]) {
      const html = render(r);
      expect(html).toContain("document truncated");
      expect(html).toContain("Huge &lt;b&gt;log&lt;/b&gt;");
    }
    expect(render(found)).not.toContain("truncated");
  });

  it("shows a refusal without citations", () => {
    const html = render({ ...found, found: false, answer: "not found in this workspace", reason: "weak_evidence", citations: [] });
    expect(html).toContain("not found in this workspace");
    expect(html).not.toContain("href=");
  });

  it("labels canned demo answers", () => {
    expect(render({ ...found, demo: true })).toContain("Demo");
    expect(render(found)).not.toContain("Demo");
  });

  it("links sheets to the sheet editor and comments to their document", () => {
    expect(citationHref({ kind: "sheet", file_id: "s1" })).toBe("/app/sheet/s1");
    expect(citationHref({ kind: "comment", file_id: "d1" })).toBe("/app/doc/d1");
    expect(citationHref({ kind: "doc", file_id: "a/../b" })).toBe("/app/doc/a%2F..%2Fb");
  });
});
