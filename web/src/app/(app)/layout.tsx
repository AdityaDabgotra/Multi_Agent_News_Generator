import { getServerSession } from "next-auth";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { Shell } from "@/components/Shell";
import { authOptions, isAllowed } from "@/lib/auth";

export default async function AppLayout({ children }: { children: ReactNode }) {
  const session = await getServerSession(authOptions);
  if (!session?.user || !isAllowed(session.user.email)) redirect("/login");
  return <Shell user={session.user}>{children}</Shell>;
}
