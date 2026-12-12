"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import RunBadge from "@/components/dq/RunBadge";
import { api, atLeast, type Org, type Workspace } from "@/lib/api";
import { when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

export default function OrgHome() {
  const { orgId } = useParams<{ orgId: string }>();
  const router = useRouter();
  const org = useLoad(() => api<Org>(`/api/orgs/${orgId}`), [orgId]);
  const ws = useLoad(() => api<Workspace[]>(`/api/orgs/${orgId}/workspaces`), [orgId]);
  const [name, setName] = useState("");
  const create = useAction();
  const sample = useAction();
  const canManage = atLeast(org.data?.role, "admin");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const w = await create.run(() => api<Workspace>(`/api/orgs/${orgId}/workspaces`, { method: "POST", json: { name } }));
    if (w) router.push(`/app/${orgId}/w/${w.id}?tab=files`);
  }
  async function addSample() {
    const w = await sample.run(() => api<Workspace>(`/api/orgs/${orgId}/workspaces/sample`, { method: "POST" }));
    if (w) router.push(`/app/${orgId}/w/${w.id}`);
  }

  if (org.error) return <p className="error">{org.error}</p>;
  return (
    <>
      <div className="crumbs"><Link href="/app">Organisations</Link></div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>{org.data?.name ?? "…"}</h1>
        <span className="row">
          <span className="badge">your role: {org.data?.role}</span>
          <Link className="button" href={`/app/${orgId}/settings`}>Members & settings</Link>
        </span>
      </div>
      <h2>Workspaces</h2>
      {ws.error && <p className="error">{ws.error}</p>}
      {ws.data?.length === 0 && <p className="muted">No workspaces yet.{canManage ? " Create one for each dataset you check regularly, such as a customer export." : " Ask an admin to create one."}</p>}
      {!!ws.data?.length && (
        <div className="card">
          <table>
            <thead><tr><th>Name</th><th>Rules</th><th>Latest check</th><th>Score</th><th>Created</th></tr></thead>
            <tbody>
              {ws.data.map((w) => (
                <tr key={w.id}>
                  <td><Link href={`/app/${orgId}/w/${w.id}`}>{w.name}</Link></td>
                  <td>{w.ruleset_version ? `version ${w.ruleset_version}` : <span className="muted">none yet</span>}</td>
                  <td>{w.latest_run ? <RunBadge run={w.latest_run} /> : <span className="muted">none yet</span>}</td>
                  <td>{w.latest_run?.score != null ? w.latest_run.score.toFixed(2) : "—"}</td>
                  <td>{when(w.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canManage && (
        <form className="card" onSubmit={submit} style={{ maxWidth: 520 }}>
          <h2>New workspace</h2>
          <div className="field"><label htmlFor="wsname">Name</label><input id="wsname" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. IT service desk" /></div>
          <p className="hint">Each workspace has its own uploaded files, rules and history of checks.</p>
          {create.error && <p className="error">{create.error}</p>}
          <button className="primary" disabled={create.busy}>Create workspace</button>
        </form>
      )}
      {canManage && (
        <div className="card" style={{ maxWidth: 520 }}>
          <h2>Try it with sample data</h2>
          <p className="muted small">
            Creates a workspace with a synthetic customer file (5,008 rows with known, deliberately injected problems), its ruleset, and a
            first check with safe fixes. No real people: names are random and e-mails use reserved example domains.
          </p>
          {sample.error && <p className="error">{sample.error}</p>}
          <button onClick={addSample} disabled={sample.busy}>{sample.busy ? "Creating…" : "Create sample workspace"}</button>
        </div>
      )}
    </>
  );
}
