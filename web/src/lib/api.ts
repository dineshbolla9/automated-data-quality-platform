// Thin client for the FastAPI service. Every unsafe request carries the CSRF header the API requires.

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg}` : d.msg ?? "";
      })
      .join("; ");
  if (detail && typeof detail === "object" && "reason" in detail) return String((detail as { reason: unknown }).reason);
  return "Request failed";
}

const FRIENDLY: Record<string, string> = {
  LOGIN_BAD_CREDENTIALS: "Email or password is incorrect, or the email address has not been verified yet.",
  LOGIN_USER_NOT_VERIFIED: "Verify your email address before signing in.",
  REGISTER_USER_ALREADY_EXISTS: "An account with this email address already exists.",
  VERIFY_USER_BAD_TOKEN: "This verification link is invalid or has expired.",
  VERIFY_USER_ALREADY_VERIFIED: "This email address is already verified. You can sign in.",
  RESET_PASSWORD_BAD_TOKEN: "This reset link is invalid, expired or already used.",
};

export async function api<T = unknown>(
  path: string,
  init: RequestInit & { json?: unknown; onHeaders?: (headers: Headers) => void } = {},
): Promise<T> {
  const { json, headers, onHeaders, ...rest } = init;
  const h = new Headers(headers);
  h.set("X-CSRF-Protection", "1");
  let body = rest.body;
  if (json !== undefined) {
    h.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }
  const res = await fetch(path, { credentials: "same-origin", ...rest, headers: h, body });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      const text = describe(data.detail);
      message = FRIENDLY[text] ?? text;
    } catch {
      /* not JSON */
    }
    if (res.status === 429) message = "Too many attempts. Please wait a minute and try again.";
    throw new ApiError(res.status, message);
  }
  onHeaders?.(res.headers);
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("json") ? res.json() : res.text()) as Promise<T>;
}

export function qs(params: Record<string, string | string[] | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === "") continue;
    for (const item of Array.isArray(v) ? v : [v]) p.append(k, item);
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

export type Role = "owner" | "admin" | "analyst" | "viewer";
export const ROLE_RANK: Record<Role, number> = { viewer: 0, analyst: 1, admin: 2, owner: 3 };
export const atLeast = (role: Role | undefined, min: Role) => role != null && ROLE_RANK[role] >= ROLE_RANK[min];

export interface Me { id: string; email: string; full_name: string; is_verified: boolean }
export interface Org { id: string; name: string; plan: string; role: Role; created_at: string }
export interface LatestRun { id: string; status: RunStatus; score: number | null; passed: boolean | null; issues_total: number | null; created_at: string }
export interface Workspace {
  id: string; name: string; retention_days: number | null; created_at: string; ruleset_version: number | null; dataset_name: string | null;
  uploads: number; latest_run: LatestRun | null;
}
export interface Upload {
  id: string; filename: string; sha256: string; size_bytes: number; columns: string[]; rows_read: number; created_at: string;
  original_deleted_at: string | null;
}
export interface Preview { columns: string[]; rows: Record<string, string | number>[]; rows_total: number; row_reference: string }
export interface ProfileColumn {
  column: string; inferred_type: string; type_conformity: number; null_count: number; null_pct: number; distinct: number; unique_pct: number;
  top_values: string; min?: number | string | null; max?: number | string | null; outliers_iqr?: number | null; leading_trailing_space: number;
}
export interface Profile {
  overview: { rows: number; columns: number; exact_duplicate_rows: number; cells_missing_pct: number; candidate_keys: string[] };
  columns: ProfileColumn[];
}
export interface Ruleset { id: string; version: number; yaml: string; sha256: string; note: string | null; created_at: string; dataset: string; columns: number; rules: number }
export type RunStatus = "queued" | "running" | "succeeded" | "failed";
export type Severity = "critical" | "high" | "medium" | "low";
export interface Alert { type: string; rule_id: string; previous: number | null; current: number | null; message: string }
export interface Run {
  id: string; status: RunStatus; error: string | null; clean: boolean; upload_id: string | null; ruleset_id: string | null;
  ruleset_version: number | null; source_file: string | null; created_at: string; started_at: string | null; finished_at: string | null;
  rows: number | null; score: number | null; clean_row_rate: number | null; passed: boolean | null; issues_total: number | null;
  issues_critical: number | null; issues_high: number | null; issues_medium: number | null; issues_low: number | null;
  dimension_scores: Record<string, number> | null; seconds: number | null; alerts: Alert[] | null;
}
export interface RuleResult {
  rule_id: string; rule_type: string | null; category: string | null; dimension: string | null; columns: string | null; severity: string | null;
  evaluated: number; failed: number; pass_rate: number; description: string | null;
}
export interface RunDetail extends Run {
  summary: (Record<string, unknown> & { pass_threshold?: number; after_cleaning?: { score: number; issues_total: number; changes_applied: number } }) | null;
  rule_results: RuleResult[]; files: string[]; previous: Run | null;
}
export interface Issue {
  source_row: string; column: string; value: string; rule_id: string; rule_type: string; category: string; dimension: string;
  severity: Severity; message: string; suggested_action: string;
}
export interface IssuePage { total: number; offset: number; limit: number; items: Issue[] }
export interface HistoryPoint {
  run_id: string; started_at: string; source_file: string | null; ruleset_version: number | null; score: number; passed: boolean;
  issues_total: number; issues_critical: number; issues_high: number; clean_row_rate: number; alerts: number;
}
export const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];
export const FILE_LABEL: Record<string, string> = {
  "report.xlsx": "Excel report", "exceptions.csv": "Issues (CSV)", "summary.json": "Summary (JSON)",
  "cleaning_log.csv": "Change log (CSV)", "cleaned.csv": "Cleaned copy (CSV)",
};
