"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useMe } from "@/components/Shell";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";

export default function Account() {
  const me = useMe();
  const router = useRouter();
  const [name, setName] = useState(me?.full_name ?? "");
  const [saved, setSaved] = useState(false);
  const save = useAction();
  const [password, setPassword] = useState("");
  const [confirmText, setConfirmText] = useState("");
  const del = useAction();

  async function saveName(e: React.FormEvent) {
    e.preventDefault();
    setSaved(false);
    if (await save.run(() => api("/api/users/me", { method: "PATCH", json: { full_name: name } }).then(() => true))) setSaved(true);
  }
  async function deleteAccount(e: React.FormEvent) {
    e.preventDefault();
    if (await del.run(() => api("/api/me/delete", { method: "POST", json: { password } }).then(() => true))) router.replace("/");
  }

  return (
    <>
      <h1>Account</h1>
      <form className="card" onSubmit={saveName} style={{ maxWidth: 560 }}>
        <h2>Profile</h2>
        <p className="muted small">Email: {me?.email}</p>
        <div className="field"><label htmlFor="name">Full name</label><input id="name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} /></div>
        {save.error && <p className="error">{save.error}</p>}
        {saved && <p className="success">Saved.</p>}
        <button className="primary" disabled={save.busy}>Save</button>
      </form>
      <div className="card" style={{ maxWidth: 560 }}>
        <h2>Password</h2>
        <p className="muted small">To change your password, sign out and use “Forgot your password?”. Changing it signs out every session.</p>
      </div>
      <form className="card" onSubmit={deleteAccount} style={{ maxWidth: 560 }}>
        <h2>Delete account</h2>
        <p className="muted small">
          Deletes your account and every organisation where you are the only member, including their workspaces and uploaded
          files. If you are the only owner of an organisation that has other members, transfer ownership first. Audit log
          entries are kept by the organisations you belonged to. This cannot be undone.
        </p>
        <div className="field"><label htmlFor="pw">Your password</label><input id="pw" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        <div className="field"><label htmlFor="c">Type DELETE to confirm</label><input id="c" value={confirmText} onChange={(e) => setConfirmText(e.target.value)} /></div>
        {del.error && <p className="error">{del.error}</p>}
        <button className="danger" disabled={del.busy || confirmText !== "DELETE"}>Delete my account</button>
      </form>
    </>
  );
}
