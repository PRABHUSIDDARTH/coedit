import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { StageSeatPicker } from "./survey-step";

const render = (seatIds: string[], value = "") => renderToStaticMarkup(createElement(StageSeatPicker, { value, seatIds, disabled: false, onChange: () => {} }));

describe("StageSeatPicker", () => {
  it("is hidden without a seat of your own", () => {
    expect(render([])).toBe("");
  });

  it("offers your seats and says what the choice does and does not do", () => {
    const html = render(["seat-1", "seat-2"], "seat-2");
    expect([...html.matchAll(/<option value="([^"]*)"/g)].map((m) => m[1])).toEqual(["", "seat-1", "seat-2"]);
    expect(html).toContain("revision, contracts and architecture only");
    expect(html).toContain("$1.00");
    expect(html).toContain("prices you typed");
  });
});
