import { afterEach, describe, expect, it, vi } from "vitest";
import { driveResultMessage, moveAllBack, startDriveConnect } from "./storage";

const stubFetch = (replies: unknown[]) => {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => Response.json(replies.shift()));
  vi.stubGlobal("fetch", fetch);
  return fetch;
};

afterEach(() => vi.unstubAllGlobals());

describe("driveResultMessage", () => {
  it("says nothing without a result", () => expect(driveResultMessage(null)).toBeNull());
  it("welcomes a connection", () => expect(driveResultMessage("connected")).toEqual({ ok: true, text: "Google Drive connected." }));
  it("tells an unticked permission apart from other failures", () => {
    expect(driveResultMessage("drive_scope_not_granted")?.text).toMatch(/permission/);
    expect(driveResultMessage("denied")?.ok).toBe(false);
  });
  it("never shows an unknown code raw", () => {
    const shown = driveResultMessage("<script>x</script>");
    expect(shown?.ok).toBe(false);
    expect(shown?.text).not.toContain("script");
  });
});

describe("startDriveConnect", () => {
  it("posts and returns the consent URL", async () => {
    const fetch = stubFetch([{ url: "https://accounts.google.com/o/oauth2/v2/auth?x=1" }]);
    expect(await startDriveConnect()).toBe("https://accounts.google.com/o/oauth2/v2/auth?x=1");
    expect(fetch.mock.calls[0][0]).toBe("/api/storage/gdrive/connect");
    expect(fetch.mock.calls[0][1].method).toBe("POST");
  });
});

describe("moveAllBack", () => {
  it("repeats until nothing remains and totals the moved files", async () => {
    const fetch = stubFetch([
      { moved: 20, remaining: 5, stopped: null },
      { moved: 5, remaining: 0, stopped: null },
    ]);
    const seen: number[][] = [];
    const result = await moveAllBack((m, r) => seen.push([m, r]));
    expect(result).toEqual({ moved: 25, remaining: 0, stopped: null });
    expect(seen).toEqual([[20, 5], [25, 0]]);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("stops at once when the server says why", async () => {
    const fetch = stubFetch([{ moved: 3, remaining: 9, stopped: "quota" }]);
    expect(await moveAllBack(() => {})).toEqual({ moved: 3, remaining: 9, stopped: "quota" });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("does not loop forever when a batch moves nothing", async () => {
    const fetch = stubFetch([{ moved: 0, remaining: 4, stopped: null }]);
    expect((await moveAllBack(() => {})).remaining).toBe(4);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
