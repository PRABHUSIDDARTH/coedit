import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { SurveyGroup, SurveyStats } from "@/api/council";
import { AnswerQuality } from "./answer-quality";

const group = (n: number, mean: number | null): SurveyGroup => ({
  n,
  problem_severity: { counts: {}, mean },
  would_use: { counts: {}, mean },
  would_pay: n ? { nothing: n, "10_to_29": 0, "30_to_99": 0, under_10: 0, "100_or_more": 0 } : {},
});
const stats = {
  respondents: { first_attempt_invalid: 4, first_attempt_invalid_rate: 0.02, recovered: 4, invalid: 0, drop_rate: 0, loop_retries: 0 },
  by_attempt: { first_try: group(196, 2.63), recovered: group(0, null) },
} as unknown as SurveyStats;
const html = renderToStaticMarkup(createElement(AnswerQuality, { stats }));
const rows = [...html.matchAll(/<th scope="row"[^>]*>([^<]*)<\/th>/g)].map((m) => m[1]);

describe("AnswerQuality", () => {
  it("puts the two kinds of answer in columns so the table is narrow", () => {
    expect([...html.matchAll(/<th scope="col"[^>]*>([^<]*)<\/th>/g)].map((m) => m[1])).toEqual(["Measure", "Usable first time", "Recovered by the retry"]);
    expect(rows).toEqual(["Answers", "Severity (mean)", "Would use (mean)", "Pay: Nothing", "Pay: Under $10", "Pay: $10 to $29", "Pay: $30 to $99", "Pay: $100 or more"]);
    expect(html).toContain("table-fixed");
    expect(html).not.toContain("overflow-x-auto");
  });

  it("shows a dash where there are no answers", () => {
    expect(html).toContain("-</td>");
    expect(html).toContain("2.63</td>");
    expect(html).toContain("Dropped: 0 (0%)");
  });
});
