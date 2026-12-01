/** The public pages and the auth forms make no claim about price or plans: registration can be closed. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import HomePage from "@/app/(marketing)/page";
import { AuthForm } from "@/components/auth/auth-form";
import { Footer } from "@/components/marketing/footer";
import { MarketingNav } from "@/components/marketing/nav";
import type { RegistrationMode } from "@/api/auth";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {} }) }));

// The mobile menu is in a portal that is only drawn once opened; render its content in place.
vi.mock("@/components/ui/sheet", () => {
  const Pass = ({ children }: { children?: ReactNode }) => children ?? null;
  return { Sheet: Pass, SheetContent: Pass, SheetHeader: Pass, SheetTitle: Pass, SheetTrigger: Pass };
});

function render(node: ReactNode, mode?: RegistrationMode): string {
  const client = new QueryClient();
  if (mode) client.setQueryData(["auth-config"], { registration: mode });
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, node));
}

const count = (html: string, text: string) => html.split(text).length - 1;

// Exact phrases: the product demos on the same page have sample figures that are not Coedit's plans.
const CLAIMS = ["Start free", "Start a workspace", "Free for up to three people", "No card needed", "#pricing", ">Pricing<", "Pay for the people", "Start a team trial"];

const expectNoClaims = (html: string) => {
  for (const claim of CLAIMS) expect(html).not.toContain(claim);
};

describe("public wording", () => {
  it("offers an account in the header and the mobile menu, with no pricing link", () => {
    const html = render(createElement(MarketingNav));
    expectNoClaims(html);
    expect(count(html, ">Create an account<")).toBe(2);
    expect(count(html, 'href="/signup"')).toBe(2);
    expect(html).toContain(">Sign in<");
  });

  it("has no pricing section or free-plan claim on the home page", () => {
    const html = render(createElement(HomePage));
    expectNoClaims(html);
    expect(html).not.toContain('id="pricing"');
    expect(html).toContain("Create an account");
  });

  it("has no pricing link in the footer", () => {
    expectNoClaims(render(createElement(Footer)));
  });

  it("makes no price claim on the sign-up form in any registration mode", () => {
    for (const mode of ["open", "invite", "closed", undefined] as const) {
      const html = render(createElement(AuthForm, { mode: "signup" }), mode);
      expectNoClaims(html);
      expect(html).toContain("Use your email address and a password.");
      // the invitation note still follows what the server says
      expect(html.includes("by invitation")).toBe(mode === "invite" || mode === "closed");
    }
  });

  it("keeps the sign-in form's way to the sign-up page", () => {
    const html = render(createElement(AuthForm, { mode: "login" }));
    expectNoClaims(html);
    expect(html).toContain('href="/signup"');
    expect(html).toContain(">Create an account<");
  });
});
