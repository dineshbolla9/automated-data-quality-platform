"use client";

import { useState } from "react";
import RunBadge from "@/components/dq/RunBadge";
import { api, FILE_LABEL, qs, SEVERITIES, type IssuePage, type Run, type RunDetail, type Severity, type Upload, type Workspace } from "@/lib/api";
import { num, pct, when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

const PAGE = 50;

export default function ChecksTab({ ws, base, runs, canWrite, onChanged, version }: {
  ws: Workspace; base: string; runs: Run[]; canWrite: boolean; onChanged: () => void; version: number;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  const selected = picked ?? runs[0]?.id ?? null;
  return (
    <>
      {canWrite && <NewCheck ws={ws} base={base} version={version} onStarted={(id) => { setPicked(id); onChanged(); }} />}
      {!runs.length && <p className="muted">No checks yet.</p>}
      {!!runs.length && (
        <section className="card">
          <h2>Checks</h2>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Started</th><th>File</th><th>Rules</th><th>Result</th><th className="num">Score</th><th className="num">Issues</th><th /></tr></thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} aria-selected={r.id === selected}>
                    <td>{when(r.started_at ?? r.created_at)}</td>
                    <td>{r.source_file ?? "—"}</td>
                    <td>{r.ruleset_version ? `v${r.ruleset_version}` : "—"}</td>
                    <td><RunBadge run={r} /></td>
                    <td className="num">{r.score != null ? r.score.toFixed(2) : "—"}</td>
                    <td className="num">{num(r.issues_total)}</td>
                    <td>{r.id === selected ? <span className="muted small">shown below</span> : <button onClick={() => setPicked(r.id)}>Open</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {selected && <RunView key={selected} base={base} runId={selected} version={version} />}
    </>
  );
}

function NewCheck({ ws, base, version, onStarted }: { ws: Workspace; base: string; version: number; onStarted: (id: string) => void }) {
  const uploads = useLoad(() => api<Upload[]>(`${base}/uploads`), [base, version]);
  const usable = (uploads.data ?? []).filter((u) => !u.original_deleted_at);
  const [uploadId, setUploadId] = useState("");
  const [clean, setClean] = useState(false);
  const act = useAction();
  const chosen = uploadId || usable[0]?.id || "";

  async function start(e: React.FormEvent) {
    e.preventDefault();
    const run = await act.run(() => api<Run>(`${base}/runs`, { method: "POST", json: { upload_id: chosen, clean } }));
    if (run) onStarted(run.id);
  }
  if (!ws.ruleset_version || !usable.length) return null;
  return (
    <form className="card" onSubmit={start}>
      <h2>Run a check</h2>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <div className="field" style={{ flex: 2 }}>
          <label htmlFor="up">File</label>
          <select id="up" value={chosen} onChange={(e) => setUploadId(e.target.value)}>
            {usable.map((u) => <option key={u.id} value={u.id}>{u.filename} · {num(u.rows_read)} rows · {when(u.created_at)}</option>)}
          </select>
        </div>
        <div className="field" style={{ flex: 1 }}>
          <label><input type="checkbox" checked={clean} onChange={(e) => setClean(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />Also make a cleaned copy</label>
        </div>
        <div className="field"><button className="primary" disabled={act.busy || !chosen}>Check against rules v{ws.ruleset_version}</button></div>
      </div>
      <p className="hint">
        The cleaned copy only applies safe fixes (trimming spaces, normalising case and formats) and is checked again. Every change is listed
        in the change log. The uploaded original is never modified, and rows are never removed.
      </p>
      {act.error && <p className="error" role="alert">{act.error}</p>}
    </form>
  );
}

function RunView({ base, runId, version }: { base: string; runId: string; version: number }) {
  const run = useLoad(() => api<RunDetail>(`${base}/runs/${runId}`), [base, runId, version]);
  if (run.error) return <p className="error">{run.error}</p>;
  if (!run.data) return <p className="muted">Loading…</p>;
  const r = run.data;
  if (r.status === "queued" || r.status === "running") {
    return <section className="card"><h2>{r.source_file}</h2><p className="muted"><RunBadge run={r} /> The page updates when the check finishes.</p></section>;
  }
  if (r.status === "failed") {
    return <section className="card"><h2>{r.source_file}</h2><p><RunBadge run={r} /></p><p className="error">{r.error}</p></section>;
  }
  const prev = r.previous;
  const delta = prev?.score != null && r.score != null ? r.score - prev.score : null;
  const failing = r.rule_results.filter((x) => x.failed > 0).sort((a, b) => a.pass_rate - b.pass_rate);
  const after = r.summary?.after_cleaning;
  return (
    <>
      <section className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>{r.source_file} <RunBadge run={r} /></h2>
          <span className="muted small">Rules v{r.ruleset_version} · {when(r.finished_at)} · {r.seconds?.toFixed(1)} s</span>
        </div>
        <div className="grid kpis" style={{ marginTop: "1rem" }}>
          <div className="tile"><div className="label">Quality score</div><div className="value">{r.score?.toFixed(2)}</div>
            <div className="small muted">{delta == null ? "first check" : `${delta >= 0 ? "+" : ""}${delta.toFixed(2)} vs previous`}{r.summary?.pass_threshold != null ? ` · pass ≥ ${r.summary.pass_threshold}` : ""}</div></div>
          <div className="tile"><div className="label">Rows</div><div className="value">{num(r.rows)}</div><div className="small muted">{pct(r.clean_row_rate)} without any issue</div></div>
          <div className="tile"><div className="label">Issues</div><div className="value">{num(r.issues_total)}</div>
            <div className="small">{SEVERITIES.map((s) => <span key={s} className={`sev ${s}`} style={{ marginRight: 8 }}>{num(r[`issues_${s}`])} {s}</span>)}</div></div>
          <div className="tile"><div className="label">Failing rules</div><div className="value">{failing.length}</div><div className="small muted">of {r.rule_results.length} rules</div></div>
        </div>
        {!!r.alerts?.length && (
          <div className="notice" style={{ marginTop: "1rem" }}>
            <strong>Compared with the previous check of this dataset</strong>
            <ul className="alerts">{r.alerts.map((a, i) => <li key={i}>{a.rule_id ? <><code>{a.rule_id}</code>: </> : "The "}{a.message}</li>)}</ul>
          </div>
        )}
        {after && (
          <p className="small" style={{ marginTop: "1rem" }}>
            Cleaned copy: {num(after.changes_applied)} safe changes applied; the copy scores {after.score.toFixed(2)} with {num(after.issues_total)} issues left
            (problems that need a person, such as duplicates or missing values, are not guessed).
          </p>
        )}
        <div className="row" style={{ marginTop: "0.5rem", flexWrap: "wrap" }}>
          {r.files.map((f) => <a key={f} className="button" href={`${base}/runs/${r.id}/files/${f}`} download>{FILE_LABEL[f] ?? f}</a>)}
        </div>
      </section>

      <section className="card">
        <h2>Rules</h2>
        {r.summary && r.dimension_scores && (
          <p className="small muted">
            {Object.entries(r.dimension_scores).sort().map(([k, v]) => `${k} ${Number(v).toFixed(1)}`).join(" · ")}
          </p>
        )}
        <div className="table-wrap">
          <table>
            <thead><tr><th>Rule</th><th>Severity</th><th>Checks</th><th className="num">Failed</th><th className="num">Pass rate</th></tr></thead>
            <tbody>
              {[...failing, ...r.rule_results.filter((x) => x.failed === 0)].map((x) => (
                <tr key={x.rule_id}>
                  <td><code>{x.rule_id}</code></td>
                  <td><span className={`sev ${x.severity}`}>{x.severity}</span></td>
                  <td className="small">{x.description}</td>
                  <td className="num">{num(x.failed)}</td>
                  <td className="num">{pct(x.pass_rate, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <Issues base={base} runId={r.id} columns={[...new Set(r.rule_results.flatMap((x) => (x.columns ?? "").split(/[,;]\s*/).filter(Boolean)))]} />
    </>
  );
}

function Issues({ base, runId, columns }: { base: string; runId: string; columns: string[] }) {
  const [severity, setSeverity] = useState<Severity | "">("");
  const [column, setColumn] = useState("");
  const [offset, setOffset] = useState(0);
  const page = useLoad(
    () => api<IssuePage>(`${base}/runs/${runId}/issues${qs({ severity, column, offset: String(offset), limit: String(PAGE) })}`),
    [base, runId, severity, column, offset],
  );
  const p = page.data;
  return (
    <section className="card">
      <h2>Issues</h2>
      <div className="filters">
        <div className="field">
          <label htmlFor="sev">Severity</label>
          <select id="sev" value={severity} onChange={(e) => { setSeverity(e.target.value as Severity | ""); setOffset(0); }}>
            <option value="">all</option>{SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="col">Column</label>
          <select id="col" value={column} onChange={(e) => { setColumn(e.target.value); setOffset(0); }}>
            <option value="">all</option>{columns.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
      </div>
      {page.error && <p className="error">{page.error}</p>}
      {p && !p.total && <p className="muted small">No issues for these filters.</p>}
      {p && !!p.total && (
        <>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Row</th><th>Column</th><th>Value</th><th>Severity</th><th>Problem</th><th>Suggested action</th></tr></thead>
              <tbody>
                {p.items.map((i, k) => (
                  <tr key={`${offset}-${k}`}>
                    <td className="num">{i.source_row || "—"}</td>
                    <td>{i.column || "—"}</td>
                    <td><code>{i.value}</code></td>
                    <td><span className={`sev ${i.severity}`}>{i.severity}</span></td>
                    <td className="small">{i.message}</td>
                    <td className="small">{i.suggested_action}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <span className="muted small">{offset + 1}–{Math.min(offset + PAGE, p.total)} of {num(p.total)}</span>
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
            <button disabled={offset + PAGE >= p.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
          </div>
        </>
      )}
      <p className="hint">Row numbers match the file as opened in Excel (the header is row 1).</p>
    </section>
  );
}
