"use client";

import Link from "next/link";
import { useState } from "react";
import AuthCard from "@/components/AuthCard";
import { api } from "@/lib/api";
import { useAction, useQueryParam } from "@/lib/hooks";

export default function Reset() {
  const token = useQueryParam("token");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [done, setDone] = useState(false);
  const { busy, error, run, setError } = useAction();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password !== confirm) return setError("The passwords do not match.");
    if (await run(() => api("/api/auth/reset-password", { method: "POST", json: { token, password } }).then(() => true))) setDone(true);
  }

  if (token === null) return <AuthCard title="Reset link missing"><p>Open the link from your email, or <Link href="/forgot-password">request a new one</Link>.</p></AuthCard>;
  if (done) return <AuthCard title="Password changed"><p>All your existing sessions were signed out.</p><Link className="button primary" href="/login">Sign in</Link></AuthCard>;
  return (
    <AuthCard title="Choose a new password">
      <form onSubmit={submit}>
        <div className="field"><label htmlFor="pw">New password</label><input id="pw" type="password" autoComplete="new-password" minLength={12} maxLength={128} required value={password} onChange={(e) => setPassword(e.target.value)} /><p className="hint">At least 12 characters.</p></div>
        <div className="field"><label htmlFor="pw2">Repeat it</label><input id="pw2" type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} /></div>
        {error && <p className="error">{error}</p>}
        <button className="primary" disabled={busy || !token}>Change password</button>
      </form>
    </AuthCard>
  );
}
