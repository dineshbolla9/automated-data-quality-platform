"use client";

import Link from "next/link";
import { useState } from "react";
import AuthCard from "@/components/AuthCard";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";

export default function Forgot() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const { busy, error, run } = useAction();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (await run(() => api("/api/auth/forgot-password", { method: "POST", json: { email } }).then(() => true))) setSent(true);
  }
  return (
    <AuthCard title="Reset your password">
      {sent ? (
        <p>If an account exists for <strong>{email}</strong>, we sent a link to reset the password. It can be used once.</p>
      ) : (
        <form onSubmit={submit}>
          <div className="field"><label htmlFor="email">Email</label><input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          {error && <p className="error">{error}</p>}
          <button className="primary" disabled={busy}>Send reset link</button>
        </form>
      )}
      <p className="small" style={{ marginTop: "1rem" }}><Link href="/login">Back to sign in</Link></p>
    </AuthCard>
  );
}
