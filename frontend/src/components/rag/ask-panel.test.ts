import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { AskPanel } from "./ask-panel";

// Only the stored choice is replaced: zustand renders its initial state on the server. The real
// useCurrentWorkspace hook reads it.
const ui = vi.hoisted(() => ({ workspaceId: "" }));
vi.mock("@/stores/ui", () => ({ useUi: (select: (s: typeof ui) => unknown) => select(ui) }));

const WORKSPACES = [{ id: "w1", name: "Alpha", role: "viewer" }, { id: "w2", name: "Beta", role: "viewer" }];

function render(config: { rag_available: boolean } | undefined, viewed = "", workspaces = WORKSPACES): string {
  ui.workspaceId = viewed;
  const client = new QueryClient();
  if (config) client.setQueryData(["council-config"], config);
  client.setQueryData(["workspaces"], workspaces);
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(AskPanel)));
}

describe("the Ask workspace button", () => {
  it("is shown when the server has workspace search", () => {
    expect(render({ rag_available: true })).toContain("Ask workspace");
  });

  it("is not shown when search is off, or before the server has said", () => {
    expect(render({ rag_available: false })).toBe("");
    expect(render(undefined)).toBe("");
  });

  it("asks about the workspace being viewed, not the first one", () => {
    expect(render({ rag_available: true }, "w2")).toContain('title="Ask about Beta"');
  });

  it("falls back like the rest of the app when the stored workspace is gone", () => {
    expect(render({ rag_available: true }, "removed")).toContain('title="Ask about Alpha"');
    expect(render({ rag_available: true }, "w2", [])).toBe("");
  });
});
