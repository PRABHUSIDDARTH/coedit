import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { FixItem } from "@/lib/fix";
import { FixNotice, FixPanel, type FixState } from "./fix-panel";

const nothing = () => {};
const render = (state: FixState, notice = "", provider: string | null = null) =>
  renderToStaticMarkup(createElement(FixPanel, { state, notice, provider, onAccept: nothing, onReject: nothing, onAcceptAll: nothing, onRetry: nothing, onClose: nothing }));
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

describe("the notice that text goes to a provider", () => {
  const words = (html: string) => html.replaceAll("&#x27;", "'");

  it("names the provider, what is sent and whose key pays", () => {
    const html = words(renderToStaticMarkup(createElement(FixNotice, { provider: "anthropic" })));
    expect(html).toContain("Fix mistakes sends this document's text to Anthropic");
    expect(html).toContain("first 4,000 characters");
    expect(html).toContain("your API key");
  });

  it("is not there when no provider is used", () => {
    expect(renderToStaticMarkup(createElement(FixNotice, { provider: null }))).toBe("");
    expect(render(ready([]), "", null)).not.toContain("sends this document");
  });

  it("is in the panel in every state, so also next to Try again and Check again", () => {
    for (const state of [{ phase: "loading" }, { phase: "error", message: "x" }, ready([])] as FixState[]) {
      expect(words(render(state, "", "openai"))).toContain("sends this document's text to OpenAI");
    }
  });

  it("says after an answer that the text was sent", () => {
    expect(render(ready([], { model: "m", sentTo: "google" }))).toContain("The text was sent to Google.");
    expect(render(ready([]))).not.toContain("The text was sent to");
  });
});
