"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCouncilConfig } from "@/api/council";
import { setHostedAnswers } from "@/api/rag";
import type { Workspace } from "@/api/workspaces";
import { Switch } from "@/components/ui/switch";

/** Workspace setting: may "Ask workspace" send text to a hosted model? Off until an owner
 * turns it on. The server enforces it; this only shows and changes it. */
export function HostedAnswersToggle({ workspace }: { workspace: Workspace }) {
  const config = useCouncilConfig();
  const queries = useQueryClient();
  const change = useMutation({
    mutationFn: (on: boolean) => setHostedAnswers(workspace.id, on),
    onSettled: () => queries.invalidateQueries({ queryKey: ["workspaces"] }),
  });
  if (!config.data?.rag_available) return null;
  const owner = workspace.role === "owner";
  return (
    <div className="mt-6 max-w-md space-y-1 text-sm">
      <label className="flex items-center gap-3">
        <Switch checked={workspace.rag_hosted_answers === true} disabled={!owner || change.isPending} onCheckedChange={(on) => change.mutate(on)} />
        <span>Ask workspace: allow answers from a hosted model</span>
      </label>
      <p className="text-ink-3">
        When on, a question and matching excerpts of this workspace are sent to the model provider of the person asking.
        {!owner && " Only an owner can change this."}
      </p>
      {change.isError && <p role="alert" className="text-destructive">{change.error.message}</p>}
    </div>
  );
}
