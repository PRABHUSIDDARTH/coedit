import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

export interface DriveStatus {
  /** The server has Google OAuth settings. */
  available: boolean;
  connected: boolean;
  account_email: string | null;
  status: "ok" | "needs_reconnect" | null;
  use_for_new_files: boolean;
  /** File versions held in this Drive; disconnecting needs none left. */
  versions_in_drive: number;
}

export interface MoveBackResult {
  moved: number;
  remaining: number;
  stopped: "quota" | "unavailable" | "mismatch" | null;
}

/** What the server redirects back with (`?gdrive=<result>`), in words for the user. */
export const DRIVE_RESULT: Record<string, { ok: boolean; text: string }> = {
  connected: { ok: true, text: "Google Drive connected." },
  denied: { ok: false, text: "Google Drive was not connected: access was declined." },
  bad_state: { ok: false, text: "That connect link expired or was already used. Start again." },
  drive_scope_not_granted: { ok: false, text: "Coedit needs the Drive permission. Connect again and leave it ticked." },
  no_refresh_token: { ok: false, text: "Google didn't return what Coedit needs. Connect again." },
  code_rejected: { ok: false, text: "Google refused the sign-in. Connect again." },
  google_unreachable: { ok: false, text: "Coedit couldn't reach Google. Try again in a moment." },
  no_email: { ok: false, text: "Google didn't say which account this is. Connect again." },
  other_account_has_files: { ok: false, text: "Files are stored in the Drive you connected before. Move them back before connecting another account." },
};

export const driveResultMessage = (code: string | null): { ok: boolean; text: string } | null =>
  code ? (DRIVE_RESULT[code] ?? { ok: false, text: "Connecting Google Drive didn't finish." }) : null;

export const MOVE_BACK_STOP: Record<NonNullable<MoveBackResult["stopped"]>, string> = {
  quota: "There isn't room on this server for the rest. Free space or ask the admin, then try again.",
  unavailable: "Google Drive couldn't be read. Check the connection and try again.",
  mismatch: "A file in Drive didn't match its record, so it was left in Drive. Nothing was deleted.",
};

const KEY = ["gdrive"];

export function useDrive() {
  return useQuery({ queryKey: KEY, queryFn: () => api<DriveStatus>("/storage/gdrive") });
}

/** Start the Google sign-in: the server returns the consent URL, which the page then opens. */
export async function startDriveConnect(): Promise<string> {
  return (await api<{ url: string }>("/storage/gdrive/connect", { method: "POST" })).url;
}

export function useDriveChoice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (enabled: boolean) => api<DriveStatus>("/storage/gdrive/preference", { method: "PUT", body: { enabled } }),
    onSuccess: (data) => qc.setQueryData(KEY, data),
  });
}

export function useDriveDisconnect() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/storage/gdrive", { method: "DELETE" }),
    onSettled: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
}

/** Move versions back in batches until none remain or a batch stops early. */
export async function moveAllBack(onProgress: (moved: number, remaining: number) => void): Promise<MoveBackResult> {
  let total = 0;
  for (;;) {
    const batch = await api<MoveBackResult>("/storage/gdrive/move-back", { method: "POST" });
    total += batch.moved;
    onProgress(total, batch.remaining);
    if (batch.remaining === 0 || batch.stopped || batch.moved === 0) return { moved: total, remaining: batch.remaining, stopped: batch.stopped };
  }
}

export function useDriveMoveBack() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (onProgress: (moved: number, remaining: number) => void) => moveAllBack(onProgress),
    onSettled: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
}
