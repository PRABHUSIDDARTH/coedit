"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { ApiError } from "@/api/client";
import { useDeleteWorkspace, useRenameWorkspace, type Workspace } from "@/api/workspaces";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useUi } from "@/stores/ui";

const reason = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/** Owner-only rename and delete for the workspace shown in Settings. Errors show inline: the delete one matters most. */
export function WorkspaceAdmin({ workspace }: { workspace: Workspace }) {
  if (workspace.role !== "owner") {
    return <p className="mt-6 max-w-md text-sm text-ink-3">Only owners can rename or delete this workspace.</p>;
  }
  // Keyed so that switching workspace resets both forms.
  return <OwnerForms key={workspace.id} workspace={workspace} />;
}

function OwnerForms({ workspace }: { workspace: Workspace }) {
  const router = useRouter();
  const rename = useRenameWorkspace(workspace.id);
  const remove = useDeleteWorkspace(workspace.id);
  const setWorkspaceId = useUi((s) => s.setWorkspaceId);
  const [name, setName] = useState(workspace.name);
  const [renameError, setRenameError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState("");
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const trimmed = name.trim();

  return (
    <div className="mt-8 max-w-md space-y-8">
      <form className="space-y-2" onSubmit={(e) => {
        e.preventDefault();
        setRenameError(null);
        rename.mutate(trimmed, { onSuccess: () => toast.success("Workspace renamed"), onError: (err) => setRenameError(reason(err, "Couldn't rename the workspace")) });
      }}>
        <label htmlFor="workspace-name" className="text-sm font-medium text-ink">Workspace name</label>
        <div className="flex gap-2">
          <Input id="workspace-name" value={name} maxLength={200} onChange={(e) => { setName(e.target.value); setRenameError(null); }}
            aria-invalid={renameError ? true : undefined} aria-describedby={renameError ? "rename-error" : undefined} className="min-w-0 flex-1" />
          <Button type="submit" disabled={rename.isPending || trimmed === "" || trimmed === workspace.name}>Rename</Button>
        </div>
        {renameError && <p id="rename-error" role="alert" className="text-xs text-danger">{renameError}</p>}
      </form>

      <section aria-labelledby="delete-heading" className="space-y-3 rounded-xl border border-danger/40 p-4">
        <h3 id="delete-heading" className="text-sm font-medium text-danger">Delete workspace</h3>
        <p className="text-sm text-ink-2">
          This deletes <strong className="text-ink">{workspace.name}</strong> for every member: its folders, files, versions, comments and Council runs. It can&apos;t be undone.
        </p>
        <form className="space-y-2" onSubmit={(e) => {
          e.preventDefault();
          setDeleteError(null);
          remove.mutate(undefined, {
            onSuccess: () => { setWorkspaceId(""); toast.success(`Deleted ${workspace.name}`); router.push("/app"); },
            onError: (err) => setDeleteError(reason(err, "Couldn't delete the workspace")),
          });
        }}>
          <label htmlFor="delete-confirm" className="text-xs text-ink-3">Type the workspace name to confirm</label>
          <Input id="delete-confirm" value={confirm} autoComplete="off" onChange={(e) => { setConfirm(e.target.value); setDeleteError(null); }}
            aria-invalid={deleteError ? true : undefined} aria-describedby={deleteError ? "delete-error" : undefined} />
          <Button type="submit" variant="destructive" disabled={remove.isPending || confirm !== workspace.name}>
            {remove.isPending ? "Deleting…" : "Delete this workspace"}
          </Button>
          {deleteError && <p id="delete-error" role="alert" className="text-xs text-danger">{deleteError}</p>}
        </form>
      </section>
    </div>
  );
}
