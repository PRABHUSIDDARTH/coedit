"use client";

import { AlignHorizontalDistributeCenter, AlignVerticalDistributeCenter, LayoutGrid } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { AlignMode } from "@/lib/slide-arrange";

export type AlignTo = "selection" | "slide";

const ALIGNS: [AlignMode, string][] = [["left", "Align left"], ["center", "Align centre"], ["right", "Align right"], ["top", "Align top"], ["middle", "Align middle"], ["bottom", "Align bottom"]];

/** Toolbar menu: align and distribute the selection, relative to the selection's bounds or to the slide. */
export function ArrangeMenu({ selected, onAlign, onDistribute, disabled }: {
  selected: number;
  onAlign: (mode: AlignMode, to: AlignTo) => void;
  onDistribute: (axis: "horizontal" | "vertical") => void;
  disabled?: boolean;
}) {
  const [to, setTo] = useState<AlignTo>("selection");
  // A lone element has no "selection" to align within, so it aligns to the slide.
  const effective: AlignTo = selected < 2 ? "slide" : to;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="sm" aria-label="Arrange" title="Align and distribute" disabled={disabled || selected === 0}><LayoutGrid className="size-4" /></Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-52">
        {ALIGNS.map(([mode, label]) => <DropdownMenuItem key={mode} onSelect={() => onAlign(mode, effective)}>{label}</DropdownMenuItem>)}
        <DropdownMenuSeparator />
        <DropdownMenuItem disabled={selected < 3} onSelect={() => onDistribute("horizontal")}><AlignHorizontalDistributeCenter className="size-4" />Distribute horizontally</DropdownMenuItem>
        <DropdownMenuItem disabled={selected < 3} onSelect={() => onDistribute("vertical")}><AlignVerticalDistributeCenter className="size-4" />Distribute vertically</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>Relative to</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={effective} onValueChange={(v) => setTo(v as AlignTo)}>
          <DropdownMenuRadioItem value="selection" disabled={selected < 2}>Selection</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="slide">Slide</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
