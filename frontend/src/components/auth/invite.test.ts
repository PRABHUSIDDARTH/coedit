import { describe, expect, it } from "vitest";
import { inviteHint, registration } from "./invite";

const who = { email: "a@example.com", password: "password-1", display_name: "A" };

describe("sign-up while registration is closed", () => {
  it("asks for a code only when the server has codes", () => {
    expect(inviteHint("invite")).toEqual({ field: true, note: "Sign-up is by invitation. Enter your invite code, or use the address you were invited with." });
    expect(inviteHint("closed")).toEqual({ field: false, note: "Sign-up is by invitation: use the address you were invited with." });
  });

  it("asks nothing when it is open, or before the server has answered", () => {
    for (const mode of ["open", undefined] as const) expect(inviteHint(mode)).toEqual({ field: false, note: null });
  });

  it("sends the code trimmed, and no empty code", () => {
    expect(registration(who, "  abc-def  ")).toEqual({ ...who, invite_code: "abc-def" });
    for (const empty of ["", "   "]) expect(registration(who, empty)).toEqual(who);
  });
});
