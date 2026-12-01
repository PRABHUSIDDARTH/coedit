import { afterEach, describe, expect, it, vi } from "vitest";
import { requestFixes } from "./fix";

describe("requestFixes", () => {
  afterEach(() => vi.unstubAllGlobals());

  const sentBody = async (provider: string | null) => {
    const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => Response.json({ changes: [], model: null, truncated: false, backend: null, data_left_system: false }));
    vi.stubGlobal("fetch", fetch);
    await requestFixes("f1", "some text", provider);
    return JSON.parse(String(fetch.mock.calls[0][1].body));
  };

  it("names the provider whose notice was on screen", async () => {
    expect(await sentBody("anthropic")).toEqual({ text: "some text", noticed_provider: "anthropic" });
  });

  it("names none when no notice was shown", async () => {
    expect(await sentBody(null)).toEqual({ text: "some text" });
  });

  it("never sends the fallback consent flag", async () => {
    expect(await sentBody("openai")).not.toHaveProperty("allow_fallback");
  });
});
