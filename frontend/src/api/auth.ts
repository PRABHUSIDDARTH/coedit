import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./client";

export interface User {
  id: string;
  email: string;
  display_name: string;
  created_at: string;
  email_verified: boolean;
}

export interface Credentials {
  email: string;
  password: string;
}

export interface Registration extends Credentials {
  display_name: string;
  invite_code?: string;
}

export type RegistrationMode = "open" | "invite" | "closed";

export const ME_KEY = ["me"] as const;

/** Current user, or null when signed out. */
export function useMe() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: async (): Promise<User | null> => {
      try {
        return await api<User>("/auth/me");
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null;
        throw err;
      }
    },
    retry: false,
    staleTime: 60_000,
  });
}

/** Public: whether sign-up needs an invitation. */
export function useAuthConfig(enabled: boolean) {
  return useQuery({
    queryKey: ["auth-config"],
    queryFn: () => api<{ registration: RegistrationMode; mail_enabled: boolean }>("/auth/config"),
    enabled,
    staleTime: 60_000,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Credentials) => api<User>("/auth/login", { method: "POST", body }),
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  });
}

export function useRegister() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Registration) => api<User>("/auth/register", { method: "POST", body }),
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/auth/logout", { method: "POST" }),
    onSuccess: () => {
      // Order matters: flipping "me" to null makes RequireAuth leave the page; only then drop
      // the previous user's cached data. (qc.clear() would detach the mounted "me" observer,
      // leaving the old user on screen.)
      qc.setQueryData(ME_KEY, null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
    },
  });
}

/** Sign out of every browser and phone, this one included. */
export function useLogoutEverywhere() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/auth/logout-all", { method: "POST" }),
    onSuccess: () => {
      qc.setQueryData(ME_KEY, null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
    },
  });
}

/** Public: opens the link from the verification mail. */
export function useVerifyEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => api<void>("/auth/verify", { method: "POST", body: { token } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ME_KEY }),
  });
}

export function useResendVerification() {
  return useMutation({ mutationFn: () => api<void>("/auth/verify/resend", { method: "POST" }) });
}

/** Always answers 202, whether or not the address has an account. */
export function useForgotPassword() {
  return useMutation({
    mutationFn: (body: { email: string }) => api<Record<string, never>>("/auth/password/forgot", { method: "POST", body }),
  });
}

export function useResetPassword() {
  return useMutation({
    mutationFn: (body: { token: string; password: string }) => api<void>("/auth/password/reset", { method: "POST", body }),
  });
}

export function useUpdateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { display_name: string }) => api<User>("/auth/me", { method: "PATCH", body }),
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  });
}

/** Ends every other session; this browser keeps its own. */
export function useChangePassword() {
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) => api<void>("/auth/password/change", { method: "POST", body }),
  });
}

/** Mails a link to the new address; nothing changes until it is opened. */
export function useRequestEmailChange() {
  return useMutation({
    mutationFn: (body: { new_email: string; current_password: string }) => api<Record<string, never>>("/auth/email/change", { method: "POST", body }),
  });
}

/** Public: opens the link mailed to the new address. Signs the account out everywhere. */
export function useConfirmEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => api<void>("/auth/email/confirm", { method: "POST", body: { token } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ME_KEY }),
  });
}
