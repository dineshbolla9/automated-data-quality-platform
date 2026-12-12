"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Org } from "@/lib/api";
import { when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

export default function Orgs() {
  const router = useRouter();
  const orgs = useLoad(() => api<Org[]>("/api/orgs"), []);
  const [name, setName] = useState("");
  const create = useAction();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const org = await create.run(() => api<Org>("/api/orgs", { method: "POST", json: { name } }));
    if (org) router.push(`/app/${org.id}`);
  }

  return (
    <>
      <h1>Organisations</h1>
      {orgs.error && <p className="error">{orgs.error}</p>}
      {orgs.data && orgs.data.length === 0 && (
        <p className="muted">You are not a member of any organisation yet. Create one below, or accept an invitation from a colleague.</p>
      )}
      {orgs.data && orgs.data.length > 0 && (
        <div className="card">
          <table>
            <thead><tr><th>Name</th><th>Your role</th><th>Created</th></tr></thead>
            <tbody>
              {orgs.data.map((o) => (
                <tr key={o.id}><td><Link href={`/app/${o.id}`}>{o.name}</Link></td><td>{o.role}</td><td>{when(o.created_at)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form className="card" onSubmit={submit} style={{ maxWidth: 520 }}>
        <h2>New organisation</h2>
        <div className="field"><label htmlFor="org">Name</label><input id="org" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Acme IT Operations" /></div>
        {create.error && <p className="error">{create.error}</p>}
        <button className="primary" disabled={create.busy}>Create organisation</button>
      </form>
    </>
  );
}
