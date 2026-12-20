import { expect, it, vi } from "vitest";

const api = vi.hoisted(() => vi.fn(async () => ({})));
vi.mock("@/api/client", () => ({ api }));

it("fetchTicket cannot be steered to another endpoint by an odd file id", async () => {
  const { fetchTicket } = await import("./session");
  await fetchTicket("../auth/logout-all?");
  expect(api).toHaveBeenCalledWith("/files/..%2Fauth%2Flogout-all%3F/ws-ticket", { method: "POST" });
});
