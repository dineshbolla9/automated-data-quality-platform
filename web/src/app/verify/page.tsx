"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import AuthCard from "@/components/AuthCard";
import { api } from "@/lib/api";
import { useAction, useQueryParam } from "@/lib/hooks";

export default function Verify() {
  const token = useQueryParam("token");
  const [result, setResult] = useState<"verified" | "failed" | null>(null);
  const state = result ?? (token ? "verifying" : "idle");
  const [message, setMessage] = useState("");
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const resend = useAction();

  useEffect(() => {
    if (!token) return;
    api("/api/auth/verify", { method: "POST", json: { token } })
      .then(() => setResult("verified"))
      .catch((e: Error) => { setResult("failed"); setMessage(e.message); });
  }, [token]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (await resend.run(() => api("/api/auth/request-verify-token", { method: "POST", json: { email } }).then(() => true))) setSent(true);
  }

  if (state === "verifying") return <AuthCard title="Verifying…"><p className="muted">One moment.</p></AuthCard>;
  if (state === "verified")
    return <AuthCard title="Email verified"><p>Your account is active.</p><Link className="button primary" href="/login">Sign in</Link></AuthCard>;
  return (
    <AuthCard title={state === "failed" ? "Verification failed" : "Resend verification email"}>
      {state === "failed" && <p className="error">{message}</p>}
      {sent ? (
        <p>If an unverified account exists for that address, a new link is on its way.</p>
      ) : (
        <form onSubmit={submit}>
          <div className="field"><label htmlFor="email">Email</label><input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          {resend.error && <p className="error">{resend.error}</p>}
          <button className="primary" disabled={resend.busy}>Send a new link</button>
        </form>
      )}
    </AuthCard>
  );
}
