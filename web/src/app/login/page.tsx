"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import AuthCard from "@/components/AuthCard";
import { api } from "@/lib/api";
import { useAction, useQueryParam } from "@/lib/hooks";

export default function Login() {
  const router = useRouter();
  const next = useQueryParam("next");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const ok = await run(() =>
      api("/api/auth/login", { method: "POST", body: new URLSearchParams({ username: email, password }) }).then(() => true),
    );
    // Only same-site relative paths are accepted as a return address.
    if (ok) router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/app");
  }

  return (
    <AuthCard title="Sign in">
      <form onSubmit={submit}>
        <div className="field"><label htmlFor="email">Email</label><input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div className="field"><label htmlFor="password">Password</label><input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy} type="submit">{busy ? "Signing in…" : "Sign in"}</button>
      </form>
      <p className="small" style={{ marginTop: "1rem" }}><Link href="/forgot-password">Forgot your password?</Link> · <Link href="/register">Create an account</Link> · <Link href="/verify">Resend verification email</Link></p>
    </AuthCard>
  );
}
