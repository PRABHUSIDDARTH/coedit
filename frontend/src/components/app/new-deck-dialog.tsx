"use client";

import { useState } from "react";
import { slideFontsClass } from "@/components/editors/slides/fonts";
import { SlideView } from "@/components/editors/slides/slide-view";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TEMPLATES, type SlideTemplate } from "@/lib/slide-templates";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideSnapshot } from "@/lib/slides";
import { cn } from "@/lib/utils";

/** The template's first slide as a snapshot, for its thumbnail (Blank: an empty classic slide). */
function preview(t: SlideTemplate): { slide: SlideSnapshot; themeId: string } {
  const content = t.content();
  const first = content?.slides[0];
  const elements = (first?.elements ?? []).map((e, i) => ({ ...DEFAULTS, text: "", id: `p${i}`, z: i, ...e }));
  return { slide: { id: t.id, bg: first?.bg ?? "theme:bg", notes: "", layout: first?.layout ?? "blank", transition: { kind: "none", ms: 400 }, elements }, themeId: content?.theme ?? "classic" };
}

/** "New slides": a name and a starter deck. Loaded with next/dynamic, so the theme fonts load only when it opens. */
export function NewDeckDialog({ onSubmit, onClose }: { onSubmit: (name: string, templateId: string) => void; onClose: () => void }) {
  const [name, setName] = useState("Untitled slides");
  const [chosen, setChosen] = useState("blank");
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className={cn("sm:max-w-2xl", slideFontsClass)}>
        <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) onSubmit(name.trim(), chosen); }}>
          <DialogHeader>
            <DialogTitle>New slides</DialogTitle>
            <DialogDescription>Start blank or from a template. You can change the theme later.</DialogDescription>
          </DialogHeader>
          <div className="my-4 space-y-1.5">
            <Label htmlFor="deck-name">Name</Label>
            <Input id="deck-name" aria-label="Name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={200} onFocus={(e) => e.currentTarget.select()} />
          </div>
          <div role="radiogroup" aria-label="Template" className="grid max-h-[50vh] grid-cols-2 gap-3 overflow-y-auto sm:grid-cols-3">
            {TEMPLATES.map((t) => {
              const { slide, themeId } = preview(t);
              const on = chosen === t.id;
              return (
                <button key={t.id} type="button" role="radio" aria-checked={on} aria-label={t.name} onClick={() => setChosen(t.id)}
                  className={cn("rounded-lg border p-1.5 text-left transition-colors", on ? "border-azure ring-2 ring-azure/30" : "border-border hover:border-ink-3")}>
                  <span className="pointer-events-none block overflow-hidden rounded border border-border"><SlideView slide={slide} theme={getTheme(themeId)} scale={0.14} /></span>
                  <span className="mt-1.5 block text-sm font-medium text-ink">{t.name}</span>
                  <span className="block text-xs text-ink-3">{t.description}</span>
                </button>
              );
            })}
          </div>
          <DialogFooter className="mt-4"><Button type="button" variant="ghost" onClick={onClose}>Cancel</Button><Button type="submit" disabled={!name.trim()}>Create</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
