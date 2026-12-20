"use client";

import { Menu, Search, Share2 } from "lucide-react";
import { AvatarStack } from "@/components/presence/seat-avatar";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { KIND_META } from "@/lib/nav";
import { useUi } from "@/stores/ui";

export function TopBar() {
  const { meta, setSidebarOpen, setPaletteOpen, setShareOpen } = useUi();
  const KindIcon = meta?.kind ? KIND_META[meta.kind].icon : null;
  return (
    <header className="flex h-[calc(3rem+env(safe-area-inset-top))] shrink-0 items-center gap-2 border-b border-border bg-background px-3 pt-[env(safe-area-inset-top)]">
      <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open navigation" onClick={() => setSidebarOpen(true)}><Menu /></Button>
      <div className="flex min-w-0 flex-1 items-center gap-2 text-sm">
        {KindIcon && <KindIcon className="size-4 shrink-0 text-ink-3" aria-hidden />}
        <h1 className="truncate font-medium text-ink" title={meta?.title ?? "Home"}>{meta?.title ?? "Home"}</h1>
      </div>
      {meta && meta.peers.length > 0 && <AvatarStack people={meta.peers} size={26} />}
      {/* On phones the title gets the room: Share drops its label, and the theme switch lives in the command palette (Search). */}
      <Button variant="outline" size="sm" aria-label="Share" onClick={() => setShareOpen(true)}><Share2 /><span className="hidden sm:inline">Share</span></Button>
      <Button variant="ghost" size="icon" className="sm:hidden" aria-label="Search" onClick={() => setPaletteOpen(true)}><Search /></Button>
      <ThemeToggle className="hidden sm:inline-flex" />
    </header>
  );
}
