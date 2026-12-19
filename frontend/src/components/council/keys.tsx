"use client";

import { Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { PROVIDER_LABEL, PROVIDERS, useCouncilConfig, useKeyChange, useKeys, type Provider, type ProviderMode, type StoredKey } from "@/api/council";
import { SeatDot } from "@/components/presence/seat-avatar";
import { ErrorState, ListSkeleton } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export const providerSeat = (p: Provider) => PROVIDERS.indexOf(p) + 1;
const MODE: Record<ProviderMode, { text: string; cls: string }> = {
  live: { text: "Live", cls: "bg-success/15 text-success" },
  demo: { text: "Demo: canned text", cls: "bg-warning/20 text-warning" },
  missing: { text: "Needs a key", cls: "bg-raised text-ink-3" },
};

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

function KeyRow({ provider, stored, mode, model }: { provider: Provider; stored?: StoredKey; mode?: ProviderMode; model?: string }) {
  const last4 = stored?.last4;
  const change = useKeyChange();
  const [value, setValue] = useState("");
  const fail = (e: Error) => toast.error(e.message);
  return (
    <li className="space-y-2 rounded-lg border border-border bg-panel p-3">
      <div className="flex flex-wrap items-center gap-2">
        <SeatDot seat={providerSeat(provider)} /><span className="text-sm font-medium text-ink">{PROVIDER_LABEL[provider]}</span>
        {mode && <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${MODE[mode].cls}`}>{MODE[mode].text}</span>}
        <span className="ml-auto flex items-center gap-2">
          {last4 ? <code className="font-mono text-xs text-ink-2" title="Only the last four characters are ever shown">{stored.masked}</code> : <span className="text-xs text-ink-3">No key saved</span>}
          {last4 && <Button variant="ghost" size="icon-xs" aria-label={`Remove the ${PROVIDER_LABEL[provider]} key`} disabled={change.isPending} onClick={() => change.mutate({ provider, apiKey: null }, { onSuccess: () => toast.success("Key removed"), onError: fail })}><Trash2 /></Button>}
        </span>
      </div>
      {stored && <p className="text-[11px] text-ink-3">{stored.use_count === 0 ? "Not used yet" : `Used ${stored.use_count} time${stored.use_count === 1 ? "" : "s"}, last ${when(stored.last_used_at!)}`}{stored.rotated_at ? ` · replaced ${when(stored.rotated_at)}` : ` · saved ${when(stored.created_at)}`}</p>}
      {model && mode === "live" && <p className="font-mono text-[11px] text-ink-3">{model}</p>}
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); change.mutate({ provider, apiKey: value }, { onSuccess: (saved) => { setValue(""); toast.success(`${PROVIDER_LABEL[provider]} key ${(saved as StoredKey).check === "valid" ? "checked and saved" : "saved (could not check it with the provider)"}`); }, onError: fail }); }}>
        <Input type="password" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} placeholder={last4 ? "Replace the key" : "Paste an API key"} aria-label={`${PROVIDER_LABEL[provider]} API key`} className="h-8 min-w-0 flex-1" />
        <Button type="submit" size="sm" disabled={!value.trim() || change.isPending}>Save</Button>
      </form>
    </li>
  );
}

/** Your own provider keys. They are encrypted on the server and never sent back, only the last four characters. */
export function ProviderKeys() {
  const keys = useKeys();
  const config = useCouncilConfig();
  if (keys.isPending || config.isPending) return <ListSkeleton rows={3} />;
  if (keys.isError) return <ErrorState title="Keys didn't load" error={keys.error} onRetry={() => keys.refetch()} className="py-6" />;
  const stored = new Map(keys.data.map((k) => [k.provider, k]));
  const info = new Map(config.data?.providers.map((p) => [p.provider, p]));
  return (
    <ul className="space-y-2" aria-label="Provider keys">
      {PROVIDERS.map((p) => <KeyRow key={p} provider={p} stored={stored.get(p)} mode={info.get(p)?.mode} model={info.get(p)?.model} />)}
    </ul>
  );
}
