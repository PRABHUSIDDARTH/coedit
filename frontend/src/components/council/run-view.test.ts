import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Run, RunStep } from "@/api/council";
import { RunView } from "./run-view";

const step = (over: Partial<RunStep> = {}): RunStep => ({ stage: "draft", provider: "seat-1", model: "m", input_tokens: 1, output_tokens: 1, cost_usd: "0", ok: true, error: null, scores: null, timeout_seconds: 300, sdk_retries: 0, retry_of: null, ...over });
const run = (over: Partial<Run> = {}): Run => ({
  id: "r", output_folder_id: null, synth_provider: "seat-1", status: "done", token_cap: 100, cost_cap_usd: "1", tokens_used: 1, cost_usd: "0", error: null,
  created_at: "2026-11-28T00:00:00Z", finished_at: null, steps: [step()], report: [], has_survey: true, single_model: false,
  timeouts: 0, retries: 0, partial: false, failed_stage: null, resume_stages: [], ...over,
});
const render = (r: Run) => renderToStaticMarkup(createElement(RunView, { run: r, tree: undefined }));

describe("RunView", () => {
  it("calls a complete run done", () => {
    const html = render(run());
    expect(html).toContain(">Done</span>");
    expect(html).not.toContain("Partial");
  });

  it.each(["done", "failed", "capped"] as const)("marks a partial run and names the stage, whatever its status (%s)", (status) => {
    const html = render(run({ status, partial: true, failed_stage: "synthesis", resume_stages: ["synthesis", "architecture"] }));
    expect(html).toContain("Partial: failed at synthesis");
    expect(html).not.toContain(">Done</span>");
    expect(html).not.toContain(">Failed</span>");
    expect(html).toContain("Everything made before it was kept");
    expect(html).toContain('aria-label="Output files"');
  });

  it("counts timeouts and retries and shows each call's time limit", () => {
    const html = render(run({ timeouts: 1, retries: 2, steps: [step({ ok: false, error: "timed out after 300 s", sdk_retries: 1 }), step({ stage: "contracts", retry_of: "repetition loop" })] }));
    expect(html).toContain("Timeouts: 1. Repeated calls: 2.");
    expect(html).toContain("timed out after 300 s");
    expect(html).toContain("time limit 300 s");
    expect(html).toContain("the client library retried once");
    expect(html).toContain("a repeat after: repetition loop");
  });

  it("says nothing was counted when there were none", () => {
    expect(render(run())).toContain("Timeouts: 0. Repeated calls: 0.");
  });
});
