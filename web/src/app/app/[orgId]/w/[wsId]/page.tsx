"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import ChecksTab from "@/components/dq/ChecksTab";
import FilesTab from "@/components/dq/FilesTab";
import HistoryTab from "@/components/dq/HistoryTab";
import RulesTab from "@/components/dq/RulesTab";
import SettingsTab from "@/components/dq/SettingsTab";
import { api, atLeast, type Org, type Run, type Workspace } from "@/lib/api";
import { useLoad, useQueryParam } from "@/lib/hooks";

const TABS = [["checks", "Checks"], ["files", "Files"], ["rules", "Rules"], ["history", "History"], ["settings", "Settings"]] as const;
type Tab = (typeof TABS)[number][0];

export default function WorkspacePage() {
  const { orgId, wsId } = useParams<{ orgId: string; wsId: string }>();
  const base = `/api/orgs/${orgId}/workspaces/${wsId}`;
  const org = useLoad(() => api<Org>(`/api/orgs/${orgId}`), [orgId]);
  const ws = useLoad(() => api<Workspace>(base), [base]);
  const initial = useQueryParam("tab");
  const [chosen, setChosen] = useState<Tab | null>(null);
  const tab: Tab = chosen ?? (TABS.some(([t]) => t === initial) ? (initial as Tab) : "checks");
  const select = useCallback((t: Tab) => {
    setChosen(t);
    window.history.replaceState(null, "", `?tab=${t}`);
  }, []);
  // A ruleset drafted from a file on the Files tab opens in the Rules editor (not saved until a person saves it).
  const [draft, setDraft] = useState<string | null>(null);

  // Follow checks from every tab: poll while one is queued or running, then reload everything once it finishes.
  const runs = useLoad(() => api<Run[]>(`${base}/runs`), [base]);
  const [version, setVersion] = useState(0);
  const reloadWs = ws.reload, reloadRuns = runs.reload;
  const active = !!runs.data?.some((r) => r.status === "queued" || r.status === "running");
  const changed = useCallback(() => { reloadWs(); reloadRuns(); setVersion((v) => v + 1); }, [reloadWs, reloadRuns]);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(reloadRuns, 2000);
    return () => clearInterval(t);
  }, [active, reloadRuns]);
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) changed();
    wasActive.current = active;
  }, [active, changed]);

  if (ws.error) return <p className="error">{ws.error}</p>;
  if (!ws.data) return <p className="muted">Loading…</p>;
  const w = ws.data;
  const role = org.data?.role;
  const canWrite = atLeast(role, "analyst");
  return (
    <>
      <div className="crumbs"><Link href="/app">Organisations</Link> / <Link href={`/app/${orgId}`}>{org.data?.name ?? "…"}</Link></div>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h1>{w.name}</h1>
        <span className="muted small">
          {active ? "Checking a file…" : w.ruleset_version ? <>Rules version {w.ruleset_version} · dataset <code>{w.dataset_name}</code></> : "No rules yet"}
        </span>
      </div>
      {(!w.uploads || !w.ruleset_version) && (
        <div className="notice">
          {!w.uploads && !w.ruleset_version && "Start on the Files tab: upload a data file, then draft rules from it on the Rules tab. "}
          {!w.uploads && !!w.ruleset_version && "Upload a data file on the Files tab to check it against the rules. "}
          {!!w.uploads && !w.ruleset_version && "Save rules on the Rules tab (you can draft them from an uploaded file) before running a check. "}
        </div>
      )}
      <div className="tabs" role="tablist">
        {TABS.map(([t, label]) => <button key={t} role="tab" aria-selected={tab === t} onClick={() => select(t)}>{label}</button>)}
      </div>
      {tab === "checks" && <ChecksTab ws={w} base={base} runs={runs.data ?? []} canWrite={canWrite} onChanged={changed} version={version} />}
      {tab === "files" && (
        <FilesTab base={base} canWrite={canWrite} onChanged={changed} version={version} onDraft={(yaml) => { setDraft(yaml); select("rules"); }} />
      )}
      {tab === "rules" && <RulesTab base={base} canWrite={canWrite} draft={draft} onDraftUsed={() => setDraft(null)} onChanged={changed} />}
      {tab === "history" && <HistoryTab base={base} version={version} />}
      {tab === "settings" && <SettingsTab ws={w} base={base} orgId={orgId} canManage={atLeast(role, "admin")} onChanged={changed} />}
    </>
  );
}
