"use client";

import Link from "next/link";
import Brand from "./Brand";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { api, ApiError, type Me } from "@/lib/api";

const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);

export default function Shell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [me, setMe] = useState<Me | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    api<Me>("/api/users/me")
      .then(setMe)
      .catch((e: ApiError) => {
        if (e.status === 401 || e.status === 403) router.replace(`/login?next=${encodeURIComponent(path)}`);
        else setFailed(e.message);
      });
  }, [router, path]);

  async function signOut() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/login");
  }

  if (failed) return <div className="narrow"><p className="error">The service is unavailable: {failed}</p></div>;
  if (!me) return <div className="narrow muted">Loading…</div>;
  return (
    <MeContext.Provider value={me}>
      <header className="topbar">
        <Brand href="/app" />
        <Link href="/app">Organisations</Link>
        <span className="spacer" />
        <span className="who">{me.email}</span>
        <Link href="/app/account">Account</Link>
        <button className="link" onClick={signOut}>Sign out</button>
      </header>
      <main className="container">{children}</main>
    </MeContext.Provider>
  );
}
