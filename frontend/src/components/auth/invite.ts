/** What the sign-up form adds while registration is closed. */
import type { Registration, RegistrationMode } from "@/api/auth";

export function inviteHint(mode: RegistrationMode | undefined): { field: boolean; note: string | null } {
  if (mode === "invite") return { field: true, note: "Sign-up is by invitation. Enter your invite code, or use the address you were invited with." };
  if (mode === "closed") return { field: false, note: "Sign-up is by invitation: use the address you were invited with." };
  return { field: false, note: null };
}

export function registration(who: Registration, code: string): Registration {
  const invite_code = code.trim();
  return invite_code ? { ...who, invite_code } : who;
}
