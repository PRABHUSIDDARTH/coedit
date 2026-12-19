"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { driveResultMessage, MOVE_BACK_STOP, startDriveConnect, useDrive, useDriveChoice, useDriveDisconnect, useDriveMoveBack } from "@/api/storage";
import { ErrorState, ListSkeleton } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

/** Shows what Google sent back after connecting (`?gdrive=…`), once, and clears it from the address. */
function useConnectResult() {
  useEffect(() => {
    const url = new URL(window.location.href);
    const message = driveResultMessage(url.searchParams.get("gdrive"));
    if (!message) return;
    (message.ok ? toast.success : toast.error)(message.text);
    url.searchParams.delete("gdrive");
    window.history.replaceState(null, "", url.pathname + url.search);
  }, []);
}

/** Connect your own Google Drive and choose to keep new files there. The server enforces every rule. */
export function DriveStorage() {
  useConnectResult();
  const drive = useDrive();
  const choice = useDriveChoice();
  const disconnect = useDriveDisconnect();
  const moveBack = useDriveMoveBack();
  const [confirming, setConfirming] = useState(false);
  const [progress, setProgress] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const fail = (e: Error) => toast.error(e.message);

  if (drive.isPending) return <ListSkeleton rows={2} />;
  if (drive.isError) return <ErrorState title="Google Drive settings didn't load" error={drive.error} onRetry={() => drive.refetch()} className="py-6" />;
  const d = drive.data;
  if (!d.available) return <p className="max-w-xl text-sm text-ink-3">Google Drive isn&apos;t set up on this server. An admin can turn it on in the server settings.</p>;

  const connect = async () => {
    setConnecting(true);
    try {
      window.location.assign(await startDriveConnect());
    } catch (e) {
      setConnecting(false);
      fail(e as Error);
    }
  };

  if (!d.connected) {
    return (
      <div className="max-w-xl space-y-3 text-sm">
        <p className="text-ink-2">Keep your uploaded files in your own Google Drive instead of on this server.</p>
        <ul className="list-disc space-y-1 pl-5 text-ink-3">
          <li>Coedit asks only to see files it creates itself, in a folder named “Coedit”. It can&apos;t see the rest of your Drive.</li>
          <li>You can disconnect at any time. Files stay readable in Coedit until you do.</li>
        </ul>
        <Button onClick={connect} disabled={connecting}>{connecting ? "Opening Google…" : "Connect Google Drive"}</Button>
      </div>
    );
  }

  const stuck = d.status !== "ok";
  const runMoveBack = () =>
    moveBack.mutate((moved, remaining) => setProgress(`${moved} moved, ${remaining} left`), {
      onSuccess: (r) => {
        setProgress(null);
        if (r.stopped) toast.error(MOVE_BACK_STOP[r.stopped]);
        else toast.success(r.moved ? `${r.moved} file version${r.moved === 1 ? "" : "s"} moved back to this server.` : "Nothing to move.");
      },
      onError: (e) => { setProgress(null); fail(e); },
    });

  return (
    <div className="max-w-xl space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-ink">Connected as <strong>{d.account_email}</strong></span>
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${stuck ? "bg-warning/20 text-warning" : "bg-success/15 text-success"}`}>{stuck ? "Needs reconnecting" : "Working"}</span>
        {stuck && <Button size="sm" onClick={connect} disabled={connecting}>Reconnect</Button>}
      </div>

      <div className="space-y-1">
        <label className="flex items-center gap-3">
          <Switch checked={d.use_for_new_files} disabled={choice.isPending || (stuck && !d.use_for_new_files)} onCheckedChange={(on) => choice.mutate(on, { onError: fail })} />
          <span>Store my new files in Google Drive</span>
        </label>
        <p className="text-ink-3">Applies to files you create from now on, and to new versions of them, whoever uploads. Files already stored stay where they are. If your Drive needs reconnecting, uploads to your files are refused until you reconnect; they never move to this server quietly.</p>
      </div>

      <div className="space-y-2 border-t border-border pt-4">
        <p className="text-ink-2">{d.versions_in_drive === 0 ? "No file versions are stored in your Drive." : `${d.versions_in_drive} file version${d.versions_in_drive === 1 ? " is" : "s are"} stored in your Drive.`}</p>
        {d.versions_in_drive > 0 && (
          <div className="space-y-1">
            <Button variant="outline" size="sm" disabled={moveBack.isPending || stuck} onClick={runMoveBack}>{moveBack.isPending ? (progress ?? "Moving…") : "Move files back to this server"}</Button>
            <p className="text-ink-3">Each file is copied, checked against its record, and only then removed from your Drive. You can&apos;t disconnect while any remain.</p>
          </div>
        )}
        {confirming ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-ink-2">Disconnect Google Drive?</span>
            <Button variant="destructive" size="sm" disabled={disconnect.isPending} onClick={() => disconnect.mutate(undefined, { onSuccess: () => { setConfirming(false); toast.success("Google Drive disconnected."); }, onError: (e) => { setConfirming(false); fail(e); } })}>Disconnect</Button>
            <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>Cancel</Button>
          </div>
        ) : (
          <Button variant="outline" size="sm" disabled={d.versions_in_drive > 0} onClick={() => setConfirming(true)}>Disconnect</Button>
        )}
      </div>
    </div>
  );
}
