/** The footer states the licence the repository really has, and every link in it goes somewhere. */
import { readFileSync } from "node:fs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import HomePage from "@/app/(marketing)/page";
import { Footer } from "./footer";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {} }) }));

// The mobile menu is in a portal that is only drawn once opened; render its content in place.
vi.mock("@/components/ui/sheet", () => {
  const Pass = ({ children }: { children?: ReactNode }) => children ?? null;
  return { Sheet: Pass, SheetContent: Pass, SheetHeader: Pass, SheetTitle: Pass, SheetTrigger: Pass };
});

const render = (node: ReactNode) => renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() }, node));
const footer = render(createElement(Footer));
const links = [...footer.matchAll(/<a [^>]*href="([^"]*)"/g)].map((m) => m[1]);
const repoFile = (path: string) => readFileSync(new URL(`../../../../${path}`, import.meta.url), "utf8");
const LICENSE_URL = "https://github.com/PRABHUSIDDARTH/coedit/blob/main/LICENSE";

describe("footer licence line", () => {
  it("does not claim that all rights are reserved", () => {
    expect(footer).not.toMatch(/all rights reserved/i);
  });

  it("names the licence in the LICENSE file, as the project declares it, and links to it", () => {
    expect(repoFile("LICENSE").slice(0, 200)).toMatch(/GNU GENERAL PUBLIC LICENSE\s+Version 3\b/);
    // "or later" is the project's choice, declared outside the licence text
    expect(repoFile("backend/pyproject.toml")).toContain('license = "GPL-3.0-or-later"');
    expect(footer.replace(/<[^>]*>/g, "")).toContain("Free software under the GNU General Public License, version 3 or later.");
    expect(links).toContain(LICENSE_URL);
  });
});

describe("footer links", () => {
  it("has no placeholder link", () => {
    expect(links.length).toBeGreaterThan(0);
    expect(links.filter((href) => href === "#" || href === "")).toEqual([]);
  });

  it("points every in-page link at a section the home page has", () => {
    const home = render(createElement(HomePage));
    const anchors = links.filter((href) => href.startsWith("#"));
    expect(anchors).toEqual(["#docs", "#sheets", "#canvas", "#council"]);
    for (const anchor of anchors) expect(home).toContain(`id="${anchor.slice(1)}"`);
  });

  it("links nowhere else: the other pages it used to name do not exist", () => {
    expect(links.filter((href) => !href.startsWith("#"))).toEqual([LICENSE_URL]);
    expect(footer).not.toMatch(/>(About|Changelog|Careers|Contact|Privacy|Terms|Security|Data processing|Company|Legal)</);
  });
});
