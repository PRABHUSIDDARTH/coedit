import { describe, expect, it } from "vitest";
import { parseAdminPreview } from "./admin";

describe("parseAdminPreview", () => {
  it("shows the preview unless it is turned off", () => {
    for (const value of [undefined, "", " ", "1"]) expect(parseAdminPreview(value)).toBe(true);
    expect(parseAdminPreview("0")).toBe(false);
  });

  it("refuses anything else, so that a typo cannot leave it on", () => {
    for (const value of ["off", "false", "no", "2"]) expect(() => parseAdminPreview(value)).toThrow(/NEXT_PUBLIC_ADMIN_PREVIEW/);
  });
});
