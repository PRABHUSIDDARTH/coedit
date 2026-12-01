import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AskPanel } from "./ask-panel";

function render(config: { rag_available: boolean } | undefined): string {
  const client = new QueryClient();
  if (config) client.setQueryData(["council-config"], config);
  client.setQueryData(["workspaces"], [{ id: "w1", name: "Team", role: "viewer" }]);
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
});
