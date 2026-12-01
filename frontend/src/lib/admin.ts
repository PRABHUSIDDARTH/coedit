/**
 * The admin console is a preview on sample data with no backend and no sign-in. A build with
 * NEXT_PUBLIC_ADMIN_PREVIEW=0 (deploy/prod) answers 404 for /admin and shows no link to it.
 */
export function parseAdminPreview(raw: string | undefined): boolean {
  const value = (raw ?? "").trim();
  if (value === "" || value === "1") return true;
  if (value === "0") return false;
  throw new Error(`NEXT_PUBLIC_ADMIN_PREVIEW must be "0" or "1" (got "${raw}")`);
}

export const ADMIN_PREVIEW = parseAdminPreview(process.env.NEXT_PUBLIC_ADMIN_PREVIEW);
