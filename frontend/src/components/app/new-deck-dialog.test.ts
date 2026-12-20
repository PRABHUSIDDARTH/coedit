// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/components/editors/slides/fonts", () => ({ slideFontsClass: "" })); // next/font runs only in the Next build

import { TEMPLATES } from "@/lib/slide-templates";
import { NewDeckDialog } from "./new-deck-dialog";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;

const onSubmit = vi.fn();
let root: Root;
beforeEach(async () => {
  onSubmit.mockReset();
  const host = document.createElement("div"); document.body.append(host);
  root = createRoot(host);
  await act(async () => root.render(createElement(NewDeckDialog, { onSubmit, onClose: () => {} })));
});
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

const nameInput = () => document.querySelector<HTMLInputElement>('input[aria-label="Name"]')!;
const create = () => [...document.querySelectorAll("button")].find((b) => b.textContent === "Create")!;
const cards = () => [...document.querySelectorAll<HTMLElement>('[role="radio"]')];

describe("NewDeckDialog", () => {
  it("shows the name and one card per template, Blank selected", () => {
    expect(nameInput().value).toBe("Untitled slides");
    expect(cards().map((c) => c.getAttribute("aria-label"))).toEqual(TEMPLATES.map((t) => t.name));
    expect(cards()[0].getAttribute("aria-checked")).toBe("true");
  });

  it("submits the chosen template", async () => {
    await act(async () => { cards().find((c) => c.getAttribute("aria-label") === "Pitch")!.click(); });
    await act(async () => { create().click(); });
    expect(onSubmit).toHaveBeenCalledWith("Untitled slides", "pitch");
  });

  it("needs a name", async () => {
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(nameInput(), "   ");
      nameInput().dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(create().disabled).toBe(true);
  });
});
