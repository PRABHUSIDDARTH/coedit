import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ConsentBody, needsConsent } from "./fix-consent";

const notice = { provider: "anthropic", version: 1, text: "Fix mistakes sends this document's text to Anthropic." };
const nothing = () => {};
const render = (over: { busy?: boolean; error?: string } = {}) =>
  renderToStaticMarkup(createElement(ConsentBody, { notice, busy: false, error: "", onAgree: nothing, onCancel: nothing, ...over })).replaceAll("&#x27;", "'");

describe("needsConsent", () => {
  const config = { fix_consent_required: true, fix_consented: false, fix_notice: notice };

  it("is true only when the server requires it and this user has not agreed", () => {
    expect(needsConsent(config)).toBe(true);
    expect(needsConsent({ ...config, fix_consented: true })).toBe(false);
    expect(needsConsent({ ...config, fix_consent_required: false })).toBe(false);
    expect(needsConsent({ ...config, fix_notice: null })).toBe(false);
    expect(needsConsent(undefined)).toBe(false);
  });
});

describe("ConsentBody", () => {
  it("shows the server's notice word for word, says it is recorded, and offers both answers", () => {
    const html = render();
    expect(html).toContain(notice.text);
    expect(html).toContain("recorded");
    expect(html).toContain("asked again if this notice changes");
    expect(html).toContain("Agree and check");
    expect(html).toContain("Cancel");
  });

  it("cannot be agreed to twice while it is being saved", () => {
    expect(render({ busy: true })).toMatch(/<button[^>]*disabled=""[^>]*>Saving…/);
  });

  it("shows why saving failed", () => {
    expect(render({ error: "The notice has changed." })).toContain('role="alert"');
    expect(render()).not.toContain('role="alert"');
  });
});
