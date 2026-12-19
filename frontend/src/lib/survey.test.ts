import { describe, expect, it } from "vitest";
import {
  artifactMime, citedFindings, clampN, distributionRows, ECHO_LABEL, payRows, percent, phaseText, progressPercent, segmentRows, SINGLE_MODEL_TEXT,
  surveyRequest, seatSurveyProblem, SURVEY_LABEL, NO_CHANGE_TEXT, orderedSegmentRows, rejectedText, rejectReason, stageSeatChoice, isEarlierFile, rerunLabel, rerunNote,
} from "./survey";
import { isActive } from "@/api/council";

const group = (n: number, mean: number) => ({
  n,
  problem_severity: { counts: { "1": 0, "2": 0, "3": n, "4": 0, "5": 0 }, mean },
  would_use: { counts: { "1": n, "2": 0, "3": 0, "4": 0, "5": 0 }, mean: 1 },
  would_pay: { nothing: n, under_10: 0, "10_to_29": 0, "30_to_99": 0, "100_or_more": 0 },
});

describe("survey helpers", () => {
  it("uses exactly the label the exports carry", () => {
    expect(SURVEY_LABEL).toBe("Simulated respondents - hypotheses to test, not market evidence");
  });

  it("keeps N inside the cap", () => {
    expect([clampN(0, 1000), clampN(5000, 1000), clampN(37.6, 1000), clampN(Number.NaN, 1000)]).toEqual([1, 1000, 38, 1]);
  });

  it("sends a seed only when one was typed", () => {
    expect(surveyRequest(50, "")).toEqual({ n: 50 });
    expect(surveyRequest(50, " 7 ")).toEqual({ n: 50, seed: 7 });
    expect(surveyRequest(50, "-1")).toEqual({ n: 50 });
    expect(surveyRequest(50, "abc")).toEqual({ n: 50 });
  });

  it("asks your own seat to play the respondents, in batches, with its own cap", () => {
    expect(surveyRequest(3000, "", { seat: "openai", capUsd: "2.00" })).toEqual({ n: 3000, respondent_seat: "openai", batch_size: 20, respondent_cost_cap_usd: "2.00" });
    expect(surveyRequest(50, "", { seat: "", capUsd: "2.00" })).toEqual({ n: 50 });
  });

  it("blocks a seat survey that the estimate says is over the cap", () => {
    expect(seatSurveyProblem("", "0", undefined)).toBeNull();
    expect(seatSurveyProblem("openai", "0", undefined)).toMatch(/spend cap/);
    expect(seatSurveyProblem("openai", "1", "0.5")).toBeNull();
    expect(seatSurveyProblem("openai", "1", "15.07")).toMatch(/about \$15\.07, over your cap of \$1\.00/);
  });

  it("counts valid and invalid answers as progress", () => {
    expect(progressPercent({ total: 200, valid: 90, invalid: 10, remaining: 100 })).toBe(50);
    expect(progressPercent({ total: 0, valid: 0, invalid: 0, remaining: 0 })).toBe(0);
  });

  it("names every survey phase, and treats cancelled as final", () => {
    for (const s of ["surveying", "revising", "contracting"] as const) {
      expect(phaseText(s)).not.toBe("");
      expect(isActive(s)).toBe(true);
    }
    expect(isActive("cancelled")).toBe(false);
  });

  it("gives all five scores with their share of the people", () => {
    const rows = distributionRows({ counts: { "1": 1, "2": 0, "3": 0, "4": 0, "5": 3 }, mean: 4 }, 4);
    expect(rows.map((r) => [r.score, r.count, r.percent])).toEqual([[1, 1, 25], [2, 0, 0], [3, 0, 0], [4, 0, 0], [5, 3, 75]]);
  });

  it("lists a segment's values, largest first", () => {
    expect(segmentRows({ role: { a: group(2, 3), b: group(9, 4) } }, "role").map(([v]) => v)).toEqual(["b", "a"]);
    expect(segmentRows({}, "role")).toEqual([]);
  });

  it("resolves the findings a change cites, skipping unknown ids", () => {
    const findings = [{ id: "C1", kind: "concern", summary: "price" }];
    expect(citedFindings(["C1", "Z9"], findings).map((f) => f.summary)).toEqual(["price"]);
  });

  it("keeps the pay bands in band order whatever order the object's keys arrive in", () => {
    // PostgreSQL JSONB returns keys shortest first: the order seen on screen after the first real run
    const fromServer = { nothing: 7, "10_to_29": 4, "30_to_99": 0, under_10: 14, "100_or_more": 0 };
    expect(payRows(fromServer, 25).map((r) => r.label)).toEqual(["Nothing", "Under $10", "$10 to $29", "$30 to $99", "$100 or more"]);
    expect(payRows(fromServer, 25).map((r) => [r.count, r.percent])).toEqual([[7, 28], [14, 56], [4, 16], [0, 0], [0, 0]]);
    expect(payRows({}, 0).map((r) => r.percent)).toEqual([0, 0, 0, 0, 0]);
  });

  it("uses exactly the sampler-echo wording", () => {
    expect(ECHO_LABEL).toBe("These differ because the personas were given different budgets, not because the model learned anything about real users.");
  });

  it("says how many patches were rejected and why", () => {
    expect(rejectedText({})).toBe("");
    expect(rejectedText({ find_not_in_plan: 1 })).toBe("1 patch rejected: the text to find is not in the plan (1)");
    expect(rejectedText({ unknown_finding: 2, assigned_attribute_finding: 1, brand_new_code: 1 })).toBe(
      "4 patches rejected: cites a finding that does not exist (2); brand new code (1); cites a finding about an attribute the sampler assigned (1)",
    );
  });

  it("states plainly that nothing changed", () => {
    expect(NO_CHANGE_TEXT).toMatch(/^The survey did not change the plan\./);
  });

  it("orders budget and pain segments by band and other attributes by size", () => {
    const g = (n: number) => group(n, 3);
    const segments = { budget_band: { high: g(9), "no budget": g(1), medium: g(5), low: g(7) }, pain_severity: { severe: g(9), none: g(1) }, role: { a: g(2), b: g(9) } };
    expect(orderedSegmentRows(segments, "budget_band").map(([v]) => v)).toEqual(["no budget", "low", "medium", "high"]);
    expect(orderedSegmentRows(segments, "pain_severity").map(([v]) => v)).toEqual(["none", "severe"]);
    expect(orderedSegmentRows(segments, "role").map(([v]) => v)).toEqual(["b", "a"]);
  });

  it("words every rejection code the server can send", () => {
    for (const code of ["not_a_patch", "unknown_op", "no_find", "no_text", "find_not_in_plan", "find_not_unique", "find_not_whole_sentences", "insert_not_at_sentence_end", "text_not_whole_sentences", "breaks_sentences", "no_op", "near_duplicate", "text_already_in_plan", "overlaps_earlier_patch", "no_finding_ids", "unknown_finding", "assigned_attribute_finding", "finding_below_threshold"]) {
      expect(rejectReason(code), code).not.toBe(code.replace(/_/g, " ") === "not a patch" ? "" : code.replace(/_/g, " "));
    }
  });

  it("sends a stage seat only while that seat is still in the form", () => {
    expect(stageSeatChoice("seat-2", ["seat-1", "seat-2"])).toBe("seat-2");
    expect(stageSeatChoice("seat-3", ["seat-1"])).toBe("");
    expect(stageSeatChoice("", ["seat-1"])).toBe("");
  });

  it("recognises a file that was not regenerated, by its header only", () => {
    expect(isEarlierFile("> Simulated respondents\n> EARLIER FILE: made from the original plan\n\n# x")).toBe(true);
    expect(isEarlierFile("# x\n" + "y\n".repeat(400) + "EARLIER FILE: text")).toBe(false);
  });

  it("says where a re-run of a partial run goes on, and that a full one repeats everything", () => {
    expect(rerunLabel(null)).toBe("Re-run the stages after the survey");
    expect(rerunLabel("synthesis")).toBe("Resume from synthesis");
    expect(rerunNote(["synthesis", "architecture"])).toMatch(/^Runs only: synthesis, architecture\. The revised plan and everything already made are kept\./);
    expect(rerunNote([])).toMatch(/^Revision, contracts, drafts, critiques, the final files and architecture run again/);
  });

  it("calls a one-model council what it is", () => {
    expect(SINGLE_MODEL_TEXT).toMatch(/single underlying model/i);
    expect(SINGLE_MODEL_TEXT).toMatch(/not a multi-model debate/);
  });

  it("formats a share as a percentage", () => {
    expect([percent(0), percent(0.5), percent(0.0667), percent(undefined)]).toEqual(["0%", "50%", "7%", "0%"]);
  });

  it("picks a download type by file name", () => {
    expect([artifactMime("a.json"), artifactMime("openapi.yaml"), artifactMime("PRD.md")]).toEqual(["application/json", "application/yaml", "text/markdown"]);
  });
});
