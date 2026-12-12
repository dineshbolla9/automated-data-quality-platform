"use client";

import { useState } from "react";
import { api, type Ruleset } from "@/lib/api";
import { when } from "@/lib/format";
import { useAction, useLoad } from "@/lib/hooks";

interface Check { valid: boolean; error: string | null; dataset?: string; columns?: number; rules?: number }

export default function RulesTab({ base, canWrite, draft, onDraftUsed, onChanged }: {
  base: string; canWrite: boolean; draft: string | null; onDraftUsed: () => void; onChanged: () => void;
}) {
  const versions = useLoad(() => api<Ruleset[]>(`${base}/rulesets`), [base]);
  const current = versions.data?.[0] ?? null;
  // A draft from the Files tab opens in the editor (this tab mounts when it is chosen); it is not saved until a person saves it.
  const [text, setText] = useState<string | null>(draft);
  const [fromDraft, setFromDraft] = useState(draft != null);
  const [note, setNote] = useState("");
  const [check, setCheck] = useState<Check | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [viewing, setViewing] = useState<Ruleset | null>(null);
  const act = useAction();

  const value = text ?? current?.yaml ?? "";
  const dirty = value !== (current?.yaml ?? "");

  async function validate() {
    const c = await act.run(() => api<Check>(`${base}/ruleset/check`, { method: "POST", json: { yaml: value } }));
    if (c) setCheck(c);
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setMsg(null);
    const saved = await act.run(() => api<Ruleset>(`${base}/ruleset`, { method: "PUT", json: { yaml: value, note: note || null } }));
    if (saved) {
      setMsg(saved.id === current?.id ? "No changes: this is already the current version." : `Saved as version ${saved.version}.`);
      setText(null);
      setFromDraft(false);
      onDraftUsed();
      setNote("");
      setCheck(null);
      versions.reload();
      onChanged();
    }
  }

  return (
    <div className="split">
      <form className="card" onSubmit={save}>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>{current ? `Rules · version ${current.version}` : "Rules"}</h2>
          {dirty && <span className="badge">{fromDraft ? "draft from file, not saved" : "unsaved changes"}</span>}
        </div>
        {fromDraft && (
          <p className="notice small">
            This draft was inferred from one file: types, allowed values and ranges describe that file, not necessarily what is correct.
            Review every rule before saving.
          </p>
        )}
        {!current && !dirty && <p className="muted small">No rules yet. Draft them from an uploaded file on the Files tab, or write them here.</p>}
        <textarea
          className="code"
          aria-label="Ruleset YAML"
          spellCheck={false}
          readOnly={!canWrite}
          value={value}
          onChange={(e) => { setText(e.target.value); setCheck(null); setMsg(null); }}
          placeholder={"dataset: customers\nprimary_key: [customer_id]\ncolumns:\n  email: {required: true, format: email}"}
        />
        {check && (check.valid
          ? <p className="success">Valid: dataset <code>{check.dataset}</code>, {check.columns} columns, {check.rules} cross-field rules.</p>
          : <p className="error" role="alert">{check.error}</p>)}
        {act.error && <p className="error" role="alert">{act.error}</p>}
        {msg && <p className="success">{msg}</p>}
        {canWrite && (
          <>
            <div className="field" style={{ marginTop: "0.75rem" }}><label htmlFor="note">Note for this version (optional)</label>
              <input id="note" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. allow IE as a country" /></div>
            <div className="row">
              <button type="button" onClick={validate} disabled={act.busy || !value.trim()}>Check syntax</button>
              <button className="primary" disabled={act.busy || !dirty || !value.trim()}>Save as new version</button>
              {dirty && (current || fromDraft) && <button type="button" onClick={() => { setText(null); setFromDraft(false); setCheck(null); onDraftUsed(); }}>Discard changes</button>}
            </div>
          </>
        )}
        <p className="hint">
          Saving never edits an earlier version: each check records the version it used, so past results stay explainable. The format is
          described in the project&apos;s docs/rules_reference.md.
        </p>
      </form>

      <section className="card">
        <h2>Versions</h2>
        {!versions.data?.length && <p className="muted small">None yet.</p>}
        {!!versions.data?.length && (
          <table>
            <thead><tr><th>Version</th><th>Saved</th><th>Note</th><th /></tr></thead>
            <tbody>
              {versions.data.map((v) => (
                <tr key={v.id}>
                  <td>v{v.version}{v.id === current?.id && <span className="muted small"> · current</span>}</td>
                  <td>{when(v.created_at)}</td>
                  <td className="small">{v.note ?? ""}</td>
                  <td><button type="button" onClick={() => setViewing(viewing?.id === v.id ? null : v)}>{viewing?.id === v.id ? "Hide" : "View"}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {viewing && (
          <>
            <h3>Version {viewing.version}</h3>
            <pre className="code" style={{ whiteSpace: "pre-wrap", fontSize: "0.8rem" }}>{viewing.yaml}</pre>
            {canWrite && viewing.id !== current?.id && (
              <button type="button" onClick={() => { setText(viewing.yaml); setFromDraft(false); setCheck(null); }}>Load into editor</button>
            )}
          </>
        )}
      </section>
    </div>
  );
}
