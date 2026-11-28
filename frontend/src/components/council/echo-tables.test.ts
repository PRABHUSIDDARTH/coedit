/** Static rendering with react-dom/server (no DOM library): order, wording and table classes.
 *  Whether the tables FIT a narrow screen is layout, which this cannot show. */
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ASSIGNED_NOTE, ECHO_LABEL } from "@/lib/survey";
import { EchoTables } from "./echo-tables";
import type { SurveyEchoRow } from "@/api/council";

const row = (n: number, deals: Record<string, number>): SurveyEchoRow => ({
  n,
  would_use: { "1": 1, "2": 0, "3": 0, "4": 0, "5": 0 },
  // as PostgreSQL JSONB returns keys: shortest first
  would_pay: { nothing: 1, "10_to_29": 0, "30_to_99": 0, under_10: 0, "100_or_more": 0 },
  dealbreakers: deals,
});

// rows and columns in the order seen on screen after the second real run
const ECHO = {
  budget_band: {
    low: row(64, { other: 0.14, "ease of use": 0.2, "price and cost": 0.66 }),
    high: row(21, { other: 0.33, "ease of use": 0.1, "price and cost": 0.57 }),
    medium: row(70, { other: 0.27, "ease of use": 0.21, "price and cost": 0.52 }),
    "no budget": row(45, { other: 0.07, "ease of use": 0, "price and cost": 0.93 }),
  },
  pain_severity: {
    mild: row(62, { other: 1 }),
    none: row(36, { other: 1 }),
    severe: row(38, { other: 1 }),
    moderate: row(64, { other: 1 }),
  },
};

const html = renderToStaticMarkup(createElement(EchoTables, { echo: ECHO }));
const tables = [...html.matchAll(/<table[\s\S]*?<\/table>/g)].map((m) => m[0]);
const bandNames = (table: string) => [...table.matchAll(/<th scope="row"[^>]*>([^<]*)<\/th>/g)].map((m) => m[1]);
const columnNames = (table: string) => [...table.matchAll(/<th scope="col"[^>]*>(?:<abbr[^>]*>)?([^<]*)/g)].map((m) => m[1]);

describe("EchoTables", () => {
  it("lists budget rows as none, low, medium, high and pain rows as none, mild, moderate, severe", () => {
    expect(tables).toHaveLength(6); // would use, would pay and dealbreaker for each attribute
    for (const table of tables.slice(0, 3)) expect(bandNames(table)).toEqual(["no budget", "low", "medium", "high"]);
    for (const table of tables.slice(3)) expect(bandNames(table)).toEqual(["none", "mild", "moderate", "severe"]);
  });

  it("does not depend on the key order of the data", () => {
    const flip = <T>(o: Record<string, T>): Record<string, T> => Object.fromEntries(Object.entries(o).reverse());
    const reversed = {
      pain_severity: flip(ECHO.pain_severity),
      budget_band: flip(Object.fromEntries(Object.entries(ECHO.budget_band).map(([k, v]) => [k, { ...v, would_pay: flip(v.would_pay), would_use: flip(v.would_use), dealbreakers: flip(v.dealbreakers) }]))),
    };
    expect(renderToStaticMarkup(createElement(EchoTables, { echo: reversed }))).toBe(html);
  });

  it("keeps pay columns in band order", () => {
    expect(columnNames(tables[1])).toEqual(["Band", "n", "$0", "&lt;$10", "$10-29", "$30-99", "$100+"]);
  });

  it("letters the dealbreaker columns, commonest first and other last, with a legend", () => {
    expect(columnNames(tables[2])).toEqual(["Band", "n", "A", "B", "C"]);
    const legend = [...html.matchAll(/<li[^>]*><span[^>]*>([A-F])<\/span> ([^<]*)<\/li>/g)].map((m) => `${m[1]} ${m[2]}`);
    expect(legend.slice(0, 3)).toEqual(["A price and cost", "B ease of use", "C other"]);
  });

  it("uses fixed-width tables with at most eight columns and no sideways scrolling", () => {
    for (const table of tables) {
      expect(table).toContain("table-fixed");
      expect(columnNames(table).length).toBeLessThanOrEqual(8);
    }
    expect(html).not.toContain("overflow-x-auto");
  });

  it("carries both notes next to the tables", () => {
    expect(html).toContain(ECHO_LABEL);
    expect(html).toContain(ASSIGNED_NOTE);
  });

  it("puts values a custom weighting adds after the known ones", () => {
    const custom = { budget_band: { zeta: row(1, {}), high: row(1, {}), alpha: row(1, {}) }, pain_severity: {} };
    const out = renderToStaticMarkup(createElement(EchoTables, { echo: custom }));
    expect(bandNames(out.match(/<table[\s\S]*?<\/table>/)![0])).toEqual(["high", "alpha", "zeta"]);
  });
});
