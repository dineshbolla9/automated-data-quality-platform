"use client";

import { ChartCard, DataTable, LineChart } from "@/components/Charts";
import { api, type HistoryPoint } from "@/lib/api";
import { num, pct, when } from "@/lib/format";
import { useLoad } from "@/lib/hooks";

export default function HistoryTab({ base, version }: { base: string; version: number }) {
  const hist = useLoad(() => api<HistoryPoint[]>(`${base}/history`), [base, version]);
  if (hist.error) return <p className="error">{hist.error}</p>;
  if (!hist.data) return <p className="muted">Loading…</p>;
  if (!hist.data.length) return <p className="muted">No completed checks yet. The trend appears after the first check.</p>;
  const rows = hist.data.map((h, i) => ({ ...h, n: `#${i + 1}`, label: `#${i + 1} ${h.source_file ?? ""}` }));
  const table = (
    <DataTable
      rows={rows}
      columns={[
        { key: "n", label: "Check" },
        { key: "started_at", label: "Started", format: (v: string) => when(v) },
        { key: "source_file", label: "File" },
        { key: "ruleset_version", label: "Rules", format: (v: number | null) => (v ? `v${v}` : "—") },
        { key: "score", label: "Score", num: true, format: (v: number) => v.toFixed(2) },
        { key: "passed", label: "Result", format: (v: boolean) => (v ? "PASS" : "FAIL") },
        { key: "issues_total", label: "Issues", num: true, format: (v: number) => num(v) },
        { key: "issues_critical", label: "Critical", num: true, format: (v: number) => num(v) },
        { key: "clean_row_rate", label: "Rows without issues", num: true, format: (v: number) => pct(v) },
        { key: "alerts", label: "Regression alerts", num: true, format: (v: number) => num(v) },
      ]}
    />
  );
  return (
    <>
      <ChartCard
        title="Quality score by check"
        caption="Oldest first. A change of rules version between checks also changes what the score measures."
        chart={<LineChart rows={rows} x="n" yMax={100} yFormat={(v) => v.toFixed(0)} series={[{ key: "score", label: "Quality score", color: "var(--series-1)", format: (v) => v.toFixed(2) }]} />}
        table={table}
      />
      <ChartCard
        title="Issues by check"
        caption="All issues and the critical ones, per check."
        chart={
          <LineChart
            rows={rows}
            x="n"
            yFormat={(v) => num(v)}
            series={[
              { key: "issues_total", label: "All issues", color: "var(--series-1)", format: (v) => num(v) },
              { key: "issues_critical", label: "Critical", color: "var(--series-2)", format: (v) => num(v) },
            ]}
          />
        }
        table={table}
      />
    </>
  );
}
