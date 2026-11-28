import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CUSTOM, CustomSeats, newSeat, seatProblem, toRequest, type SeatDraft } from "./custom-seats";

const presets = [
  { id: "groq", label: "Groq", base_url: "https://api.groq.com/openai/v1", needs_key: true },
  { id: "ollama", label: "Ollama (local)", base_url: "http://host.docker.internal:11434/v1", needs_key: false },
];
const ready = { ...newSeat(1), apiKey: "k", model: "m", priceIn: "0", priceOut: "0" };

describe("seatProblem", () => {
  it("refuses a seat without a price, but accepts 0 (free / local)", () => {
    expect(seatProblem({ ...ready, priceIn: "" }, presets)).toMatch(/price/);
    expect(seatProblem({ ...ready, priceOut: "" }, presets)).toMatch(/price/);
    expect(seatProblem({ ...ready, priceIn: "-1" }, presets)).toMatch(/price/);
    expect(seatProblem(ready, presets)).toBeNull();
  });
  it("asks for a key only where the preset needs one", () => {
    expect(seatProblem({ ...ready, apiKey: "" }, presets)).toMatch(/needs an API key/);
    expect(seatProblem({ ...ready, preset: "ollama", apiKey: "" }, presets)).toBeNull();
  });
  it("needs a model, a base URL for custom seats and a token cap", () => {
    expect(seatProblem({ ...ready, model: " " }, presets)).toMatch(/model/);
    expect(seatProblem({ ...ready, preset: CUSTOM }, presets)).toMatch(/base URL/);
    expect(seatProblem({ ...ready, tokenCap: 0 }, presets)).toMatch(/token cap/);
  });
});

describe("toRequest", () => {
  it("sends a preset id or a base URL, trims, and keeps prices as strings", () => {
    expect(toRequest({ ...ready, apiKey: " k ", model: " m " })).toMatchObject({ preset: "groq", base_url: null, api_key: "k", model: "m", price_in: "0" });
    expect(toRequest({ ...ready, preset: CUSTOM, baseUrl: " http://h/v1 ", apiKey: "" })).toMatchObject({ preset: null, base_url: "http://h/v1", api_key: null });
  });
});

const seat = (over: Partial<SeatDraft> = {}): SeatDraft => ({ ...newSeat(1), preset: "custom", baseUrl: "http://localhost:8009/v1", model: "m", priceIn: "0", priceOut: "0", ...over });

describe("seat timeout", () => {
  it("is left to the server unless typed", () => {
    expect(toRequest(seat()).timeout_seconds).toBeNull();
    expect(toRequest(seat({ timeout: " 240 " })).timeout_seconds).toBe(240);
  });

  it("must be a whole number from 10 to 900", () => {
    for (const timeout of ["", "10", "900"]) expect(seatProblem(seat({ timeout }), []), timeout).toBeNull();
    for (const timeout of ["9", "901", "12.5", "soon"]) expect(seatProblem(seat({ timeout }), []), timeout).toBe("The call timeout is a whole number of seconds from 10 to 900.");
  });

  it("has its own field that explains the defaults", () => {
    const html = renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() },
      createElement(CustomSeats, { seats: [seat()], setSeats: () => {}, presets: [], allowLocal: true, workspaceId: "w", disabled: false })));
    expect(html).toContain("Call timeout, seconds");
    expect(html).toContain("300 local, 110 other");
  });
});
