"use client";

import { useRef, useState } from "react";
import { api, type Preview, type Profile, type Upload } from "@/lib/api";
import { bytes, num, pct, when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

export default function FilesTab({ base, canWrite, onChanged, version, onDraft }: {
  base: string; canWrite: boolean; onChanged: () => void; version: number; onDraft: (yaml: string) => void;
}) {
  const uploads = useLoad(() => api<Upload[]>(`${base}/uploads`), [base, version]);
  const [picked, setPicked] = useState<string | null>(null);
  const selected = picked ?? uploads.data?.[0]?.id ?? null;
  const file = useRef<HTMLInputElement>(null);
  const act = useAction();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const f = file.current?.files?.[0];
    if (!f) return;
    const body = new FormData();
    body.append("file", f);
    const up = await act.run(() => api<Upload>(`${base}/uploads`, { method: "POST", body }));
    if (up) {
      if (file.current) file.current.value = "";
      setPicked(up.id);
      uploads.reload();
      onChanged();
    }
  }

  const current = uploads.data?.find((u) => u.id === selected);
  return (
    <>
      {canWrite && (
        <form className="card" onSubmit={submit}>
          <h2>Upload a file</h2>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div className="field" style={{ flex: 1 }}><label htmlFor="f">CSV or Excel (.xlsx) file</label><input id="f" ref={file} type="file" accept=".csv,.xlsx" required /></div>
            <div className="field"><button className="primary" disabled={act.busy}>{act.busy ? "Uploading…" : "Upload"}</button></div>
          </div>
          <p className="hint">The file is stored exactly as uploaded, read-only, with its SHA-256 fingerprint. Checks and fixes never change it.</p>
          {act.error && <p className="error" role="alert">{act.error}</p>}
        </form>
      )}
      {uploads.error && <p className="error">{uploads.error}</p>}
      {uploads.data?.length === 0 && <p className="muted">No files uploaded yet.</p>}
      {!!uploads.data?.length && (
        <section className="card">
          <h2>Files</h2>
          <div className="table-wrap">
            <table>
              <thead><tr><th>File</th><th className="num">Rows</th><th className="num">Columns</th><th className="num">Size</th><th>Uploaded</th><th>SHA-256</th><th /></tr></thead>
              <tbody>
                {uploads.data.map((u) => (
                  <tr key={u.id}>
                    <td>{u.filename}{u.original_deleted_at && <span className="muted small"> · original deleted by retention</span>}</td>
                    <td className="num">{num(u.rows_read)}</td>
                    <td className="num">{u.columns.length}</td>
                    <td className="num">{bytes(u.size_bytes)}</td>
                    <td>{when(u.created_at)}</td>
                    <td><code title={u.sha256}>{u.sha256.slice(0, 12)}…</code></td>
                    <td>{u.id === selected ? <span className="muted small">shown below</span> : <button onClick={() => setPicked(u.id)}>Open</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {current && !current.original_deleted_at && <FileView key={current.id} base={base} upload={current} canWrite={canWrite} onDraft={onDraft} />}
    </>
  );
}

function FileView({ base, upload, canWrite, onDraft }: { base: string; upload: Upload; canWrite: boolean; onDraft: (yaml: string) => void }) {
  const preview = useLoad(() => api<Preview>(`${base}/uploads/${upload.id}/preview`), [base, upload.id]);
  const [profile, setProfile] = useState<Profile | null>(null);
  const act = useAction();

  async function loadProfile() {
    const p = await act.run(() => api<Profile>(`${base}/uploads/${upload.id}/profile`));
    if (p) setProfile(p);
  }
  async function draft() {
    const d = await act.run(() => api<{ yaml: string }>(`${base}/uploads/${upload.id}/draft-ruleset`, { method: "POST" }));
    if (d) onDraft(d.yaml);
  }

  const p = preview.data;
  return (
    <>
      <section className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>{upload.filename}</h2>
          <span className="row">
            <button onClick={loadProfile} disabled={act.busy}>Profile the columns</button>
            {canWrite && <button onClick={draft} disabled={act.busy}>Draft rules from this file</button>}
          </span>
        </div>
        {act.error && <p className="error" role="alert">{act.error}</p>}
        {preview.error && <p className="error">{preview.error}</p>}
        {p && (
          <>
            <p className="muted small">First {p.rows.length} of {num(p.rows_total)} rows, exactly as read. {p.row_reference}</p>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Row</th>{p.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                <tbody>
                  {p.rows.map((r) => (
                    <tr key={String(r.source_row)}><td className="num muted">{r.source_row}</td>{p.columns.map((c) => <td key={c}><code>{String(r[c] ?? "")}</code></td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
      {profile && (
        <section className="card">
          <h2>Column profile</h2>
          <p className="muted small">
            {num(profile.overview.rows)} rows · {profile.overview.columns} columns · {num(profile.overview.exact_duplicate_rows)} exact duplicate rows ·{" "}
            {pct(profile.overview.cells_missing_pct, 2)} of cells empty
            {profile.overview.candidate_keys?.length ? ` · possible keys: ${profile.overview.candidate_keys.join(", ")}` : ""}
          </p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Column</th><th>Looks like</th><th className="num">Matches type</th><th className="num">Empty</th><th className="num">Distinct</th><th className="num">Spaces at ends</th><th>Most common</th></tr></thead>
              <tbody>
                {profile.columns.map((c) => (
                  <tr key={c.column}>
                    <td><code>{c.column}</code></td>
                    <td>{c.inferred_type}</td>
                    <td className="num">{pct(c.type_conformity)}</td>
                    <td className="num">{num(c.null_count)}</td>
                    <td className="num">{num(c.distinct)}</td>
                    <td className="num">{num(c.leading_trailing_space)}</td>
                    <td className="small">{c.top_values}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
