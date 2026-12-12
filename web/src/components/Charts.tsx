"use client";

// Small dependency-free SVG charts. Thin marks, recessive grid, one axis, a hover tooltip on every chart,
// a legend for multi-series charts, and a table view so no value depends on colour or hover alone.

import { useEffect, useMemo, useRef, useState } from "react";

/** Width of an element in CSS pixels, so SVG units equal pixels and text keeps its real size. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(280, Math.round(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

export interface Series { key: string; label: string; color: string; format: (v: number) => string }

function niceMax(v: number) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v) ?? v;
}

export function LineChart({ rows, x, series, height = 240, yMax, yFormat }: {
  rows: Record<string, unknown>[]; x: string; series: Series[]; height?: number; yMax?: number; yFormat: (v: number) => string;
}) {
  const [ref, W] = useWidth<HTMLDivElement>();
  const H = height, L = 48, R = 12, T = 10, B = 26;
  const [hover, setHover] = useState<number | null>(null);
  const top = useMemo(() => {
    if (yMax != null) return yMax;
    const values = rows.flatMap((r) => series.map((s) => Number(r[s.key]))).filter((v) => Number.isFinite(v));
    return niceMax(Math.max(0, ...values));
  }, [rows, series, yMax]);
  if (!rows.length) return <p className="muted small">No data for these filters.</p>;
  const sx = (i: number) => L + (rows.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (rows.length - 1));
  const sy = (v: number) => T + (1 - v / top) * (H - T - B);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * top);
  const labelEvery = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor((W - L - R) / 80))));

  function move(e: React.MouseEvent<SVGRectElement>) {
    const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    const i = Math.round(((px - L) / (W - L - R)) * (rows.length - 1));
    setHover(Math.min(rows.length - 1, Math.max(0, i)));
  }

  const hx = hover != null ? sx(hover) : 0;
  return (
    <div className="chart" ref={ref}>
      {series.length > 1 && (
        <div className="legend">{series.map((s) => <span key={s.key}><span className="swatch" style={{ background: s.color }} />{s.label}</span>)}</div>
      )}
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={series.map((s) => s.label).join(", ")}>
        <g className="axis">
          {ticks.map((t) => (
            <g key={t}>
              <line className="gridline" x1={L} x2={W - R} y1={sy(t)} y2={sy(t)} />
              <text x={L - 6} y={sy(t) + 4} textAnchor="end">{yFormat(t)}</text>
            </g>
          ))}
          {rows.map((r, i) => i % labelEvery === 0 && (
            <text key={i} x={sx(i)} y={H - 6} textAnchor="middle">{String(r[x]).slice(0, 10)}</text>
          ))}
        </g>
        {series.map((s) => {
          const pts = rows.map((r, i) => [sx(i), Number(r[s.key])] as const).filter(([, v]) => Number.isFinite(v));
          return <polyline key={s.key} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round"
            points={pts.map(([px, v]) => `${px},${sy(v)}`).join(" ")} />;
        })}
        {hover != null && (
          <g>
            <line x1={hx} x2={hx} y1={T} y2={H - B} stroke="var(--text-2)" strokeDasharray="3 3" />
            {series.map((s) => {
              const v = Number(rows[hover][s.key]);
              return Number.isFinite(v) && <circle key={s.key} cx={hx} cy={sy(v)} r={4} fill={s.color} stroke="var(--surface)" strokeWidth={2} />;
            })}
          </g>
        )}
        <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent" onMouseMove={move} onMouseLeave={() => setHover(null)} />
      </svg>
      {hover != null && (
        <div className="tooltip" style={hx > W / 2 ? { right: W - hx + 12, top: 8 } : { left: hx + 12, top: 8 }}>
          <strong>{String(rows[hover][x]).slice(0, 10)}</strong>
          {series.map((s) => {
            const v = Number(rows[hover][s.key]);
            return <div key={s.key}><span className="swatch" style={{ background: s.color, display: "inline-block", width: 8, height: 8, marginRight: 6 }} />{s.label}: {rows[hover][s.key] == null ? "—" : s.format(v)}</div>;
          })}
        </div>
      )}
    </div>
  );
}

export function BarChart({ rows, label, value, format, max, color = "var(--series-1)", note }: {
  rows: Record<string, unknown>[]; label: string; value: string; format: (v: number) => string; max?: number; color?: string;
  note?: (r: Record<string, unknown>) => string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  if (!rows.length) return <p className="muted small">No data for these filters.</p>;
  const values = rows.map((r) => (r[value] == null ? null : Number(r[value])));
  const top = max ?? niceMax(Math.max(0, ...values.map((v) => v ?? 0)));
  return (
    <div className="bars" role="list">
      {rows.map((r, i) => {
        const v = values[i];
        return (
          <div key={i} role="listitem" className={`bar-row${hover === i ? " hover" : ""}`} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <span className="bar-label" title={String(r[label])}>{String(r[label])}</span>
            <span className="bar-track">
              {v != null && <span className="bar" style={{ width: `${Math.max(0.5, (v / top) * 100)}%`, background: color }} />}
            </span>
            <span className="bar-value">{v == null ? "not available" : format(v)}</span>
            {hover === i && note && <span className="tooltip" style={{ left: "30%", top: "100%", zIndex: 2 }}>{note(r)}</span>}
          </div>
        );
      })}
    </div>
  );
}

export function DataTable({ rows, columns }: {
  rows: Record<string, unknown>[]; columns: { key: string; label: string; format?: (v: never) => string; num?: boolean }[];
}) {
  if (!rows.length) return <p className="muted small">No rows.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{columns.map((c) => <th key={c.key} className={c.num ? "num" : undefined}>{c.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c.key} className={c.num ? "num" : undefined}>
                  {c.format ? c.format(r[c.key] as never) : r[c.key] == null ? "—" : String(r[c.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ChartCard({ title, caption, chart, table }: { title: string; caption?: string; chart: React.ReactNode; table: React.ReactNode }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>{title}</h2>
        <button className="link small" onClick={() => setAsTable((t) => !t)}>{asTable ? "Show chart" : "Show table"}</button>
      </div>
      {caption && <p className="muted small" style={{ marginTop: 4 }}>{caption}</p>}
      {asTable ? table : chart}
    </section>
  );
}
