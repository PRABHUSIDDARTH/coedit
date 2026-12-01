import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AdminShell } from "@/components/admin/admin-shell";
import { ADMIN_PREVIEW } from "@/lib/admin";

export const metadata: Metadata = { title: "Admin console" };
export default function AdminLayout({ children }: { children: React.ReactNode }) {
  if (!ADMIN_PREVIEW) notFound();
  return <AdminShell>{children}</AdminShell>;
}
