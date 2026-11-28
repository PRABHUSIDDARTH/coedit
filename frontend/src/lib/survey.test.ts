import { describe, expect, it } from "vitest";
import {
  artifactMime, citedFindings, clampN, distributionRows, phaseText, progressPercent, segmentRows, surveyRequest, SURVEY_LABEL,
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

  it("picks a download type by file name", () => {
    expect([artifactMime("a.json"), artifactMime("openapi.yaml"), artifactMime("PRD.md")]).toEqual(["application/json", "application/yaml", "text/markdown"]);
  });
});
