import { expect, test } from "@playwright/test";
import { makeFile, makeWorkspace, newUser, watch } from "./helpers";

test("every editor opens under the enforced CSP with no console errors or violations", async ({ browser }) => {
  const u = await newUser(browser, "ed");
  const w = watch(u.page);
  const ws = await makeWorkspace(u.ctx.request, "Editors");
  const routes = {
    doc: "/app/doc/", sheet: "/app/sheet/", slides: "/app/slides/", canvas: "/app/canvas/",
  } as const;
  for (const [kind, prefix] of Object.entries(routes)) {
    const f = await makeFile(u.ctx.request, ws.id, kind as keyof typeof routes, `E2E ${kind}`);
    await u.page.goto(`${prefix}${f.id}`);
    await u.page.waitForLoadState("networkidle");
    await expect(u.page.getByText(/couldn.t load|something went wrong/i), `${kind} crashed`).toHaveCount(0);
    expect(w.problems(), `${kind}:\n${w.problems().join("\n")}`).toEqual([]);
  }
  await u.ctx.close();
});

test("a sheet calculates a formula and keeps it after reload", async ({ browser }) => {
  const u = await newUser(browser, "sh");
  const ws = await makeWorkspace(u.ctx.request, "Sheets");
  const f = await makeFile(u.ctx.request, ws.id, "sheet", "Calc");
  await u.page.goto(`/app/sheet/${f.id}`);
  const grid = u.page.getByRole("grid");
  await expect(grid).toBeVisible();
  const cells = grid.getByRole("gridcell");
  await cells.nth(0).click(); await u.page.keyboard.type("2"); await u.page.keyboard.press("Enter");
  await u.page.keyboard.type("3"); await u.page.keyboard.press("Enter");
  await u.page.keyboard.type("=SUM(A1:A2)"); await u.page.keyboard.press("Enter");
  await expect(grid).toContainText("5");
  await expect(u.page.getByRole("status")).toContainText(/live/i);
  await u.page.reload();
  await expect(u.page.getByRole("grid")).toContainText("5");
  await u.ctx.close();
});
