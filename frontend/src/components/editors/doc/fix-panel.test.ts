import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { FixItem } from "@/lib/fix";
import { FixPanel, type FixState } from "./fix-panel";

const nothing = () => {};
const render = (state: FixState, notice = "") =>
  renderToStaticMarkup(createElement(FixPanel, { state, notice, onAccept: nothing, onReject: nothing, onAcceptAll: nothing, onRetry: nothing, onClose: nothing }));
const item = (id: string, over: Partial<FixItem> = {}): FixItem => ({ id, original: "recieve", replacement: "receive", reason: "spelling", position: { start: 0, end: 7 }, status: "ok", decision: "open", ...over });
const ready = (items: FixItem[], over: Partial<Extract<FixState, { phase: "ready" }>> = {}): FixState => ({ phase: "ready", items, model: "docLM-v2", truncated: false, ...over });
const buttons = (html: string) => [...html.matchAll(/<button[^>]*>(?:<svg.*?<\/svg>)?([^<]*)/g)].map((m) => m[1].trim()).filter(Boolean);

describe("FixPanel", () => {
  it("shows that it is working", () => {
    const html = render({ phase: "loading" });
    expect(html).toContain('role="status"');
    expect(html).toContain("Checking the document");
    expect(buttons(html)).toEqual([]);
  });

  it("shows the server's error, such as docLM being unavailable, with a retry", () => {
    const html = render({ phase: "error", message: "docLM unavailable. Nothing was sent to any other provider." });
    expect(html).toContain('role="alert"');
    expect(html).toContain("docLM unavailable. Nothing was sent to any other provider.");
    expect(buttons(html)).toEqual(["Try again"]);
  });

  it("says when there is nothing to change, and which model said so", () => {
    const html = render(ready([]));
    expect(html).toContain("No changes suggested");
    expect(html).toContain("Suggested by docLM-v2");
    expect(buttons(html)).toEqual(["Check again"]);
  });

  it("says when there was no text, naming no model", () => {
    const html = render(ready([], { model: null }));
    expect(html).toContain("There is no text to check yet");
    expect(html).not.toContain("Suggested by");
  });

  it("says when only the first part was checked, also with no suggestions", () => {
    for (const items of [[], [item("c1")]]) expect(render(ready(items, { truncated: true }))).toContain("Only the first part was checked");
    expect(render(ready([]))).not.toContain("Only the first part");
  });

  it("lists original, replacement and reason with accept and reject", () => {
    const html = render(ready([item("c1")]));
    for (const text of ["recieve", "receive", "spelling"]) expect(html).toContain(text);
    expect(buttons(html)).toEqual(["Accept all", "Accept", "Reject", "Check again"]);
  });

  it("offers no accept for an ambiguous suggestion, and no accept all if nothing else is open", () => {
    const html = render(ready([item("c1", { status: "ambiguous", position: null })]));
    expect(buttons(html)).toEqual(["Reject", "Check again"]);
    expect(html).toContain("not in the document exactly once");
  });

  it("shows what happened to decided suggestions and removes their buttons", () => {
    const html = render(ready([item("c1", { decision: "accepted" }), item("c2", { decision: "rejected" }), item("c3", { decision: "skipped" })]), "1 suggestion was skipped");
    for (const text of ["Accepted", "Rejected", "Skipped: the text has changed", "1 suggestion was skipped"]) expect(html).toContain(text);
    expect(buttons(html)).toEqual(["Check again"]);
  });

  it("shows model text as text and marks a deletion", () => {
    const html = render(ready([item("c1", { original: "<img src=x onerror=alert(1)>", replacement: "", reason: "<script>x</script>" })]));
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<script");
    expect(html).toContain("(delete)");
  });
});
