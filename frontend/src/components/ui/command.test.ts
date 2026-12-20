// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "./command";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
// cmdk measures its list; jsdom has no ResizeObserver or scrollIntoView
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= () => {};

afterEach(() => { document.body.innerHTML = ""; });

describe("CommandDialog", () => {
  // The palette crashed the whole app on open: the input and list need cmdk's <Command> root.
  it("opens with an input and items without throwing", async () => {
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => {
      root.render(
        createElement(CommandDialog, { open: true },
          createElement(CommandInput, { placeholder: "Search files" }),
          createElement(CommandList, null,
            createElement(CommandEmpty, null, "No match"),
            createElement(CommandGroup, { heading: "Go to" }, createElement(CommandItem, null, "Home")),
          ),
        ),
      );
    });
    expect(document.body.querySelector('input[placeholder="Search files"]')).not.toBeNull();
    expect(document.body.textContent).toContain("Home");
    await act(async () => root.unmount());
  });
});
