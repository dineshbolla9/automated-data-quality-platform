"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Workspace } from "@/lib/api";
import { useAction } from "@/lib/hooks";

export default function SettingsTab({ ws, base, orgId, canManage, onChanged }: { ws: Workspace; base: string; orgId: string; canManage: boolean; onChanged: () => void }) {
  const router = useRouter();
  const [name, setName] = useState(ws.name);
  const [retention, setRetention] = useState(ws.retention_days ? String(ws.retention_days) : "");
  const [msg, setMsg] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const act = useAction();

  async function patch(body: Record<string, unknown>, done: string) {
    setMsg(null);
    if (await act.run(() => api(base, { method: "PATCH", json: body }).then(() => true))) { setMsg(done); onChanged(); }
  }
  async function remove(e: React.FormEvent) {
    e.preventDefault();
    if (await act.run(() => api(base, { method: "DELETE" }).then(() => true))) router.replace(`/app/${orgId}`);
  }

  if (!canManage) return <p className="muted">Only organisation admins can change workspace settings.</p>;
  return (
    <>
      {act.error && <p className="error" role="alert">{act.error}</p>}
      {msg && <p className="success">{msg}</p>}
      <form className="card" style={{ maxWidth: 640 }} onSubmit={(e) => { e.preventDefault(); patch({ name }, "Renamed."); }}>
        <h2>Name</h2>
        <div className="field"><input aria-label="Workspace name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></div>
        <button className="primary" disabled={act.busy}>Rename</button>
      </form>

      <form className="card" style={{ maxWidth: 640 }} onSubmit={(e) => { e.preventDefault(); patch(retention ? { retention_days: Number(retention) } : { clear_retention: true }, "Retention saved."); }}>
        <h2>Retention of uploaded files</h2>
        <div className="field">
          <label htmlFor="ret">Delete original files after (days)</label>
          <input id="ret" type="number" min={1} max={3650} placeholder="keep until the workspace is deleted" value={retention} onChange={(e) => setRetention(e.target.value)} />
          <p className="hint">
            Checked hourly. Check results, reports and cleaned copies stay until you delete the workspace. Once an original is deleted it
            cannot be previewed or checked again.
          </p>
        </div>
        <button className="primary" disabled={act.busy}>Save retention</button>
      </form>

      <form className="card" style={{ maxWidth: 640 }} onSubmit={remove}>
        <h2>Delete workspace</h2>
        <p className="muted small">Permanently deletes the uploaded files, rules, check results and reports of this workspace. This cannot be undone.</p>
        <div className="field"><label htmlFor="d">Type the workspace name to confirm</label><input id="d" value={typed} onChange={(e) => setTyped(e.target.value)} /></div>
        <button className="danger" disabled={act.busy || typed !== ws.name}>Delete workspace</button>
      </form>
    </>
  );
}
