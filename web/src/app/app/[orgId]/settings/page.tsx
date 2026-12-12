"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useMe } from "@/components/Shell";
import { api, atLeast, type Org, type Role } from "@/lib/api";
import { when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

interface Member { user_id: string; email: string; full_name: string; role: Role; joined_at: string }
interface Invite { id: string; email: string; role: Role; created_at: string; expires_at: string; accepted_at: string | null }
interface Key { id: string; name: string; prefix: string; role: Role; created_at: string; last_used_at: string | null; revoked_at: string | null; key?: string }
interface AuditEvent { id: number; action: string; actor_user_id: string | null; actor_api_key_id: string | null; target_type: string | null; target_id: string | null; ip: string | null; details: Record<string, unknown>; created_at: string }

const ROLES: Role[] = ["viewer", "analyst", "admin", "owner"];
const ROLE_HELP: Record<Role, string> = {
  viewer: "read uploads, rules, check results, history and downloads",
  analyst: "also upload files, edit and save rules and run checks",
  admin: "also manage workspaces, members, API keys and the audit log",
  owner: "also delete the organisation",
};

export default function OrgSettings() {
  const { orgId } = useParams<{ orgId: string }>();
  const me = useMe();
  const router = useRouter();
  const base = `/api/orgs/${orgId}`;
  const org = useLoad(() => api<Org>(base), [base]);
  const role = org.data?.role;
  const isAdmin = atLeast(role, "admin");
  const members = useLoad(() => api<Member[]>(`${base}/members`), [base]);
  const act = useAction();

  async function changeRole(m: Member, r: Role) {
    await act.run(() => api(`${base}/members/${m.user_id}`, { method: "PATCH", json: { role: r } }));
    members.reload();
  }
  async function remove(m: Member) {
    const self = m.user_id === me?.id;
    if (!confirm(self ? "Leave this organisation?" : `Remove ${m.email} from the organisation?`)) return;
    const ok = await act.run(() => api(`${base}/members/${m.user_id}`, { method: "DELETE" }).then(() => true));
    if (ok && self) router.replace("/app");
    else members.reload();
  }

  if (org.error) return <p className="error">{org.error}</p>;
  return (
    <>
      <div className="crumbs"><Link href="/app">Organisations</Link> / <Link href={`/app/${orgId}`}>{org.data?.name ?? "…"}</Link></div>
      <h1>Members & settings</h1>
      {act.error && <p className="error" role="alert">{act.error}</p>}

      <section className="card">
        <h2>Members</h2>
        <p className="muted small">{ROLES.map((r) => `${r}: ${ROLE_HELP[r]}`).join(" · ")}</p>
        <table>
          <thead><tr><th>Member</th><th>Role</th><th>Joined</th><th /></tr></thead>
          <tbody>
            {members.data?.map((m) => (
              <tr key={m.user_id}>
                <td>{m.full_name || m.email}<div className="muted small">{m.email}</div></td>
                <td>
                  {isAdmin && m.user_id !== me?.id ? (
                    <select aria-label={`Role for ${m.email}`} value={m.role} disabled={act.busy} onChange={(e) => changeRole(m, e.target.value as Role)}>
                      {ROLES.filter((r) => role === "owner" || r !== "owner").map((r) => <option key={r} value={r}>{r}</option>)}
                      {role !== "owner" && m.role === "owner" && <option value="owner">owner</option>}
                    </select>
                  ) : m.role}
                </td>
                <td>{when(m.joined_at)}</td>
                <td>
                  {m.user_id === me?.id ? <button onClick={() => remove(m)} disabled={act.busy}>Leave</button>
                    : isAdmin && <button className="danger" onClick={() => remove(m)} disabled={act.busy}>Remove</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {isAdmin && <Invitations base={base} role={role!} />}
      {isAdmin && <ApiKeys base={base} />}
      {isAdmin && <Audit base={base} members={members.data ?? []} />}

      {isAdmin && org.data && <RenameOrg key={org.data.name} base={base} name={org.data.name} onDone={org.reload} />}
      {role === "owner" && <DeleteOrg base={base} name={org.data?.name ?? ""} />}
    </>
  );
}

function Invitations({ base, role }: { base: string; role: Role }) {
  const list = useLoad(() => api<Invite[]>(`${base}/invitations`), [base]);
  const [email, setEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<Role>("viewer");
  const [sent, setSent] = useState<string | null>(null);
  const act = useAction();
  async function invite(e: React.FormEvent) {
    e.preventDefault();
    setSent(null);
    if (await act.run(() => api(`${base}/invitations`, { method: "POST", json: { email, role: inviteRole } }))) {
      setSent(email);
      setEmail("");
      list.reload();
    }
  }
  async function revoke(id: string) {
    await act.run(() => api(`${base}/invitations/${id}`, { method: "DELETE" }));
    list.reload();
  }
  const pending = list.data?.filter((i) => !i.accepted_at) ?? [];
  return (
    <section className="card">
      <h2>Invitations</h2>
      <form className="row" onSubmit={invite} style={{ alignItems: "flex-end" }}>
        <div style={{ flex: 2 }}><label htmlFor="inv">Email</label><input id="inv" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div style={{ flex: 1 }}>
          <label htmlFor="invrole">Role</label>
          <select id="invrole" value={inviteRole} onChange={(e) => setInviteRole(e.target.value as Role)}>
            {ROLES.filter((r) => role === "owner" || r !== "owner").map((r) => <option key={r}>{r}</option>)}
          </select>
        </div>
        <button className="primary" disabled={act.busy}>Send invitation</button>
      </form>
      {act.error && <p className="error">{act.error}</p>}
      {sent && <p className="success">Invitation emailed to {sent}. It expires in 7 days.</p>}
      {pending.length > 0 && (
        <table style={{ marginTop: "1rem" }}>
          <thead><tr><th>Email</th><th>Role</th><th>Expires</th><th /></tr></thead>
          <tbody>{pending.map((i) => (
            <tr key={i.id}><td>{i.email}</td><td>{i.role}</td><td>{when(i.expires_at)}</td><td><button onClick={() => revoke(i.id)} disabled={act.busy}>Revoke</button></td></tr>
          ))}</tbody>
        </table>
      )}
    </section>
  );
}

function ApiKeys({ base }: { base: string }) {
  const list = useLoad(() => api<Key[]>(`${base}/api-keys`), [base]);
  const [name, setName] = useState("");
  const [keyRole, setKeyRole] = useState<Role>("viewer");
  const [created, setCreated] = useState<Key | null>(null);
  const act = useAction();
  async function create(e: React.FormEvent) {
    e.preventDefault();
    const k = await act.run(() => api<Key>(`${base}/api-keys`, { method: "POST", json: { name, role: keyRole } }));
    if (k) { setCreated(k); setName(""); list.reload(); }
  }
  async function revoke(k: Key) {
    if (!confirm(`Revoke the key “${k.name}”? Anything using it stops working immediately.`)) return;
    await act.run(() => api(`${base}/api-keys/${k.id}`, { method: "DELETE" }));
    list.reload();
  }
  return (
    <section className="card">
      <h2>API keys</h2>
      <p className="muted small">For data pipelines and scheduled jobs. Send the key in the <code>X-API-Key</code> header; an analyst key can upload a file (<code>POST …/workspaces/&#123;id&#125;/uploads</code>) and start a check (<code>POST …/runs</code>), see the API documentation. Keys work in this organisation only and can never manage members, keys or the organisation.</p>
      <form className="row" onSubmit={create} style={{ alignItems: "flex-end" }}>
        <div style={{ flex: 2 }}><label htmlFor="kn">Name</label><input id="kn" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Nightly export pipeline" /></div>
        <div style={{ flex: 1 }}>
          <label htmlFor="kr">Access</label>
          <select id="kr" value={keyRole} onChange={(e) => setKeyRole(e.target.value as Role)}>
            <option value="viewer">viewer (read)</option><option value="analyst">analyst (read + upload and run checks)</option>
          </select>
        </div>
        <button className="primary" disabled={act.busy}>Create key</button>
      </form>
      {act.error && <p className="error">{act.error}</p>}
      {created?.key && (
        <div className="notice" style={{ marginTop: "1rem" }}>
          Copy this key now. It is shown only once and is stored only as a hash.
          <div className="row" style={{ marginTop: 6 }}>
            <code style={{ wordBreak: "break-all" }}>{created.key}</code>
            <button type="button" onClick={() => navigator.clipboard.writeText(created.key!)}>Copy</button>
            <button type="button" onClick={() => setCreated(null)}>Done</button>
          </div>
        </div>
      )}
      {!!list.data?.length && (
        <table style={{ marginTop: "1rem" }}>
          <thead><tr><th>Name</th><th>Key starts</th><th>Access</th><th>Last used</th><th>Status</th><th /></tr></thead>
          <tbody>{list.data.map((k) => (
            <tr key={k.id}>
              <td>{k.name}</td><td><code>sk_{k.prefix}_…</code></td><td>{k.role}</td><td>{when(k.last_used_at)}</td>
              <td>{k.revoked_at ? <span className="badge bad">revoked</span> : <span className="badge ok">active</span>}</td>
              <td>{!k.revoked_at && <button onClick={() => revoke(k)} disabled={act.busy}>Revoke</button>}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </section>
  );
}

function RenameOrg({ base, name, onDone }: { base: string; name: string; onDone: () => void }) {
  const [value, setValue] = useState(name);
  const act = useAction();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (await act.run(() => api(base, { method: "PATCH", json: { name: value } }).then(() => true))) onDone();
  }
  return (
    <form className="card" onSubmit={submit} style={{ maxWidth: 560 }}>
      <h2>Organisation name</h2>
      <div className="field"><input aria-label="Organisation name" required maxLength={120} value={value} onChange={(e) => setValue(e.target.value)} /></div>
      {act.error && <p className="error">{act.error}</p>}
      <button className="primary" disabled={act.busy || value === name}>Rename</button>
    </form>
  );
}

const PAGE = 50;

function Audit({ base, members }: { base: string; members: Member[] }) {
  const first = useLoad(() => api<AuditEvent[]>(`${base}/audit?limit=${PAGE}`), [base]);
  const [older, setOlder] = useState<{ events: AuditEvent[]; more: boolean }>({ events: [], more: true });
  const act = useAction();
  const events = [...(first.data ?? []), ...older.events];
  const more = (first.data?.length ?? 0) === PAGE && older.more;
  const who = (e: AuditEvent) =>
    e.actor_api_key_id ? "API key" : members.find((m) => m.user_id === e.actor_user_id)?.email ?? (e.actor_user_id ? "former member" : "system");

  async function loadOlder() {
    const before = events[events.length - 1].id;
    const page = await act.run(() => api<AuditEvent[]>(`${base}/audit?limit=${PAGE}&before_id=${before}`));
    if (page) setOlder((o) => ({ events: [...o.events, ...page], more: page.length === PAGE }));
  }
  function refresh() {
    setOlder({ events: [], more: true });
    first.reload();
  }

  return (
    <section className="card">
      <div className="row" style={{ justifyContent: "space-between" }}><h2 style={{ margin: 0 }}>Audit log</h2><button onClick={refresh} disabled={act.busy}>Refresh</button></div>
      <p className="muted small">Append-only record of security-relevant actions in this organisation.</p>
      {(act.error || first.error) && <p className="error">{act.error ?? first.error}</p>}
      <div className="table-wrap">
        <table>
          <thead><tr><th>When</th><th>Action</th><th>By</th><th>Target</th><th>Details</th></tr></thead>
          <tbody>{events.map((e) => (
            <tr key={e.id}>
              <td className="small">{when(e.created_at)}</td><td><code>{e.action}</code></td><td className="small">{who(e)}</td>
              <td className="small">{e.target_type ?? ""}</td>
              <td className="small muted" style={{ maxWidth: 360, wordBreak: "break-word" }}>{Object.keys(e.details ?? {}).length ? JSON.stringify(e.details).slice(0, 240) : ""}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {more && events.length > 0 && <button style={{ marginTop: 8 }} disabled={act.busy} onClick={loadOlder}>Load older events</button>}
    </section>
  );
}

function DeleteOrg({ base, name }: { base: string; name: string }) {
  const router = useRouter();
  const [typed, setTyped] = useState("");
  const act = useAction();
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (await act.run(() => api(base, { method: "DELETE" }).then(() => true))) router.replace("/app");
  }
  return (
    <form className="card" onSubmit={submit} style={{ maxWidth: 560 }}>
      <h2>Delete organisation</h2>
      <p className="muted small">Permanently deletes every workspace, uploaded file, ruleset, check result, invitation and API key of this organisation. The audit log entries are kept. This cannot be undone.</p>
      <div className="field"><label htmlFor="del">Type the organisation name to confirm</label><input id="del" value={typed} onChange={(e) => setTyped(e.target.value)} /></div>
      {act.error && <p className="error">{act.error}</p>}
      <button className="danger" disabled={act.busy || typed !== name || !name}>Delete organisation</button>
    </form>
  );
}
