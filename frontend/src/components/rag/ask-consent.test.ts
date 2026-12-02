import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ConsentBody } from "@/components/editors/doc/fix-consent";
import { needsAskConsent } from "./ask-consent";

const notice = { provider: "anthropic", version: 1, text: "Ask workspace sends your question and passages to Anthropic." };

describe("needsAskConsent", () => {
  const info = { required: true, consented: false, notice };

  it("is true only when the server requires it, this user has not agreed, and it has a notice", () => {
    expect(needsAskConsent(info)).toBe(true);
    expect(needsAskConsent({ ...info, consented: true })).toBe(false);
    expect(needsAskConsent({ ...info, required: false })).toBe(false);
    expect(needsAskConsent({ ...info, notice: null })).toBe(false);
  });

  it("is false while the answer is not known: the server refuses anyway, and says so", () => {
    expect(needsAskConsent(undefined)).toBe(false);
  });
});

describe("the dialog Ask workspace shares with Fix mistakes", () => {
  const render = (agreeLabel?: string) =>
    renderToStaticMarkup(
      createElement(ConsentBody, { notice, busy: false, error: "", onAgree: () => {}, onCancel: () => {}, agreeLabel }),
    );

  it("shows the server's notice and offers a button that names what happens next", () => {
    const html = render("Agree and ask");
    expect(html).toContain("Ask workspace sends your question");
    expect(html).toContain("Agree and ask");
    expect(html).not.toContain("Agree and check");
  });

  it("still says 'Agree and check' for Fix mistakes", () => {
    expect(render()).toContain("Agree and check");
  });
});
