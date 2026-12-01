import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Role, Workspace } from "@/api/workspaces";
import { HostedAnswersToggle } from "./hosted-toggle";

const workspace = (role: Role, on?: boolean): Workspace => ({ id: "w1", name: "Alpha", role, rag_hosted_answers: on });

function render(w: Workspace, available = true): string {
  const client = new QueryClient();
  client.setQueryData(["council-config"], { rag_available: available });
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(HostedAnswersToggle, { workspace: w })));
}

const button = (html: string) => html.match(/<button[^>]*role="switch"[^>]*>/)?.[0] ?? "";

describe("the hosted answers switch in workspace settings", () => {
  it("is off unless the workspace says it is on", () => {
    expect(button(render(workspace("owner")))).toContain('aria-checked="false"');
    expect(button(render(workspace("owner", false)))).toContain('aria-checked="false"');
    expect(button(render(workspace("owner", true)))).toContain('aria-checked="true"');
  });

  it("can be changed by the owner only", () => {
    expect(button(render(workspace("owner")))).not.toMatch(/\sdisabled=""/);
    for (const role of ["editor", "viewer"] as const) {
      const html = render(workspace(role, true));
      expect(button(html)).toMatch(/\sdisabled=""/);
      expect(html).toContain("Only an owner can change this");
    }
  });

  it("says what turning it on sends, and is hidden when search is off", () => {
    expect(render(workspace("owner"))).toContain("sent to the model provider");
    expect(render(workspace("owner"), false)).toBe("");
  });
});
