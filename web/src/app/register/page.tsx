"use client";

import Link from "next/link";
import { useState } from "react";
import AuthCard from "@/components/AuthCard";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";

export default function Register() {
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const [done, setDone] = useState(false);
  const [mailFailed, setMailFailed] = useState(false);
  const { busy, error, run } = useAction();
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const created = await run(() =>
      api("/api/auth/register", {
        method: "POST",
        json: form,
        onHeaders: (h) => setMailFailed(h.get("x-email-delivery") === "failed"),
      }).then(() => true),
    );
    if (created) setDone(true);
  }

  if (done && mailFailed)
    return (
      <AuthCard title="Account created">
        <p>
          Your account for <strong>{form.email}</strong> was created, but we could not send the verification email. Nothing has
          been sent to you.
        </p>
        <p className="small"><Link href="/verify">Request a new verification email</Link> in a few minutes. If it keeps failing, contact support.</p>
      </AuthCard>
    );
  if (done)
    return (
      <AuthCard title="Check your email">
        <p>We sent a verification link to <strong>{form.email}</strong>. Open it to activate your account, then sign in.</p>
        <p className="small"><Link href="/verify">Didn&apos;t get it? Resend the email</Link></p>
      </AuthCard>
    );
  return (
    <AuthCard title="Create an account">
      <form onSubmit={submit}>
        <div className="field"><label htmlFor="name">Full name</label><input id="name" autoComplete="name" value={form.full_name} onChange={set("full_name")} maxLength={200} /></div>
        <div className="field"><label htmlFor="email">Work email</label><input id="email" type="email" autoComplete="email" required value={form.email} onChange={set("email")} /></div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={form.password} onChange={set("password")} />
          <p className="hint">At least 12 characters. A short passphrase of several words works well.</p>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy} type="submit">{busy ? "Creating…" : "Create account"}</button>
      </form>
      <p className="small" style={{ marginTop: "1rem" }}>Already registered? <Link href="/login">Sign in</Link></p>
    </AuthCard>
  );
}
