export const pct = (v: number | null | undefined, digits = 1) =>
  v == null || Number.isNaN(v) ? "—" : `${(v * 100).toFixed(digits)}%`;
export const num = (v: number | null | undefined, digits = 0) =>
  v == null || Number.isNaN(v) ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
export const hours = (v: number | null | undefined) => (v == null ? "—" : v >= 48 ? `${(v / 24).toFixed(1)} d` : `${v.toFixed(1)} h`);
export const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : "—");
export const bytes = (n: number) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${(n / 1e3).toFixed(1)} KB`);
