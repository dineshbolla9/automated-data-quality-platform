"""Excel exception report (XlsxWriter).

Workbook layout:
  Executive Summary · Rule Results · Missing Values · Duplicate Records ·
  Invalid Formats · Schema Violations · Business Rules · All Exceptions ·
  Column Profile · [Cleaning Log · Before vs After] · Quality History

XlsxWriter is used for writing because it streams large sheets quickly;
openpyxl is used to read Excel inputs and to verify reports in the tests.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from dqp.engine import BUSINESS, CATEGORY, DUPLICATE, FORMAT, MISSING, RANGE, REFERENTIAL, SCHEMA, ValidationResult

MAX_SHEET_ROWS = 200_000  # per detail sheet; the complete list is always written to CSV alongside
SEVERITY_COLOURS = {"critical": "#F8D7DA", "high": "#FDE2CF", "medium": "#FFF3CD", "low": "#E2EFDA"}
SHEETS = [
    ("Missing Values", [MISSING]),
    ("Duplicate Records", [DUPLICATE]),
    ("Invalid Formats", [FORMAT, CATEGORY, RANGE]),
    ("Schema Violations", [SCHEMA]),
    ("Business Rules", [BUSINESS, REFERENTIAL]),
]
ISSUE_HEADERS = {
    "source_row": "Source row",
    "column": "Column",
    "value": "Value",
    "severity": "Severity",
    "category": "Category",
    "rule_id": "Rule",
    "message": "Problem",
    "suggested_action": "Suggested corrective action",
    "dimension": "Dimension",
    "rule_type": "Rule type",
}


def write_report(
    path: Path,
    result: ValidationResult,
    meta: dict,
    profile_columns: pd.DataFrame | None = None,
    history: pd.DataFrame | None = None,
    alerts: list[dict] | None = None,
    change_log: pd.DataFrame | None = None,
    after: ValidationResult | None = None,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Cell text from the dataset is written as text: "=..." must not become a live formula (formula injection),
    # and URLs are not turned into links.
    with pd.ExcelWriter(path, engine="xlsxwriter", engine_kwargs={"options": {"strings_to_formulas": False, "strings_to_urls": False}}) as xw:
        wb = xw.book
        f = {
            "title": wb.add_format({"bold": True, "font_size": 18, "font_color": "#1F3864"}),
            "h2": wb.add_format({"bold": True, "font_size": 12, "font_color": "#1F3864", "bottom": 1}),
            "label": wb.add_format({"bold": True, "font_color": "#404040"}),
            "wrap": wb.add_format({"text_wrap": True, "valign": "top"}),
            "score": wb.add_format({"bold": True, "font_size": 28, "num_format": "0.0"}),
            "pass": wb.add_format({"bold": True, "font_size": 14, "font_color": "#FFFFFF", "bg_color": "#2E7D32", "align": "center"}),
            "fail": wb.add_format({"bold": True, "font_size": 14, "font_color": "#FFFFFF", "bg_color": "#C62828", "align": "center"}),
            "pct": wb.add_format({"num_format": "0.00%"}),
            "num": wb.add_format({"num_format": "#,##0"}),
            "dec": wb.add_format({"num_format": "0.00"}),
            "header": wb.add_format({"bold": True, "bg_color": "#1F3864", "font_color": "#FFFFFF", "text_wrap": True, "valign": "top"}),
        }
        sev_fmt = {k: wb.add_format({"bg_color": v}) for k, v in SEVERITY_COLOURS.items()}

        _summary_sheet(wb, f, result, meta, alerts or [], after)
        _table(
            xw,
            "Rule Results",
            result.rule_results.sort_values(["failed", "severity"], ascending=[False, True]),
            f,
            widths={"rule_id": 34, "description": 60, "columns": 28},
            pct_cols=["pass_rate"],
        )

        for sheet, cats in SHEETS:
            subset = result.issues[result.issues["category"].isin(cats)]
            _issues_sheet(xw, sheet, subset, f, sev_fmt)
        _issues_sheet(xw, "All Exceptions", result.issues, f, sev_fmt)

        if profile_columns is not None:
            prof = profile_columns.drop(columns=["categories"], errors="ignore")
            _table(
                xw, "Column Profile", prof, f, widths={"top_values": 50, "top_patterns": 40}, pct_cols=["null_pct", "unique_pct", "type_conformity"]
            )
        if change_log is not None:
            _table(xw, "Cleaning Log", change_log.head(MAX_SHEET_ROWS), f, widths={"old_value": 30, "new_value": 30, "fix": 28})
        if after is not None:
            _before_after_sheet(xw, f, result, after)
        if history is not None and len(history):
            hist = history[
                [
                    "started_at",
                    "run_id",
                    "source_file",
                    "rows",
                    "score",
                    "clean_row_rate",
                    "passed",
                    "issues_total",
                    "issues_critical",
                    "issues_high",
                    "issues_medium",
                    "issues_low",
                ]
            ].sort_values("started_at")
            _table(xw, "Quality History", hist, f, widths={"started_at": 26, "source_file": 30}, pct_cols=["clean_row_rate"])
            ws = xw.sheets["Quality History"]
            if len(hist) >= 2:
                chart = wb.add_chart({"type": "line"})
                chart.add_series(
                    {
                        "name": "Quality score",
                        "categories": ["Quality History", 1, 0, len(hist), 0],
                        "values": ["Quality History", 1, 4, len(hist), 4],
                        "line": {"color": "#257de0", "width": 2},
                    }
                )
                chart.set_title({"name": "Quality score by run"})
                chart.set_legend({"none": True})
                chart.set_y_axis({"name": "Score", "max": 100})
                ws.insert_chart(len(hist) + 3, 0, chart, {"x_scale": 1.6})
    return path


def _summary_sheet(wb, f, r: ValidationResult, meta: dict, alerts: list[dict], after: ValidationResult | None) -> None:
    ws = wb.add_worksheet("Executive Summary")
    ws.set_column(0, 0, 34)
    ws.set_column(1, 1, 58)
    ws.set_column(2, 4, 16)
    ws.write(0, 0, f"Data quality report – {r.dataset}", f["title"])
    s = r.summary()
    info = [
        ("Run id", meta.get("run_id", "")),
        ("Generated (UTC)", meta.get("started_at", "")),
        ("Source file", meta.get("source_file", "")),
        ("Source SHA-256", meta.get("source_sha256", "")),
        ("Ruleset", meta.get("ruleset", "")),
        ("Rows × columns", f"{r.rows:,} × {r.columns}"),
        ("Row references", r.row_reference),
        ("Original file", "read only – never modified by this tool"),
    ]
    row = 2
    for k, v in info:
        ws.write(row, 0, k, f["label"])
        ws.write(row, 1, str(v), f["wrap"])
        row += 1

    row += 1
    ws.write(row, 0, "Quality score (0–100)", f["h2"])
    ws.write(row, 1, "Status", f["h2"])
    ws.write(row + 1, 0, s["score"], f["score"])
    ws.write(row + 1, 1, "PASS" if s["passed"] else "FAIL", f["pass"] if s["passed"] else f["fail"])
    ws.write(row + 2, 0, f"Threshold {s['pass_threshold']}; any failed critical rule = FAIL", f["wrap"])
    ws.write(row + 3, 0, "Rows with no issues", f["label"])
    ws.write(row + 3, 1, s["clean_row_rate"], f["pct"])
    ws.write(row + 4, 0, "Score method", f["label"])
    ws.write(row + 4, 1, "Severity-weighted mean of rule pass rates (critical 4, high 3, medium 2, low 1).", f["wrap"])
    row += 6

    ws.write(row, 0, "Dimension", f["header"])
    ws.write(row, 1, "Score", f["header"])
    for i, (k, v) in enumerate(sorted(s["dimension_scores"].items()), 1):
        ws.write(row + i, 0, k.capitalize())
        ws.write(row + i, 1, v, f["dec"])
    row += len(s["dimension_scores"]) + 2

    ws.write(row, 0, "Issues by severity", f["header"])
    ws.write(row, 1, "Count", f["header"])
    for i, (k, v) in enumerate(s["issues_by_severity"].items(), 1):
        ws.write(row + i, 0, k.capitalize())
        ws.write(row + i, 1, v, f["num"])
    row += 6

    ws.write(row, 0, "Issues by category", f["header"])
    ws.write(row, 1, "Count", f["header"])
    cats = s["issues_by_category"] or {"(none)": 0}
    for i, (k, v) in enumerate(sorted(cats.items(), key=lambda kv: -kv[1]), 1):
        ws.write(row + i, 0, k)
        ws.write(row + i, 1, v, f["num"])
    row += len(cats) + 2

    ws.write(row, 0, "Top failing rules", f["header"])
    ws.write(row, 1, "Description", f["header"])
    ws.write(row, 2, "Failed rows", f["header"])
    ws.write(row, 3, "Severity", f["header"])
    top = r.rule_results[r.rule_results["failed"] > 0].sort_values("failed", ascending=False).head(10)
    for i, rr in enumerate(top.itertuples(), 1):
        ws.write(row + i, 0, rr.rule_id)
        ws.write(row + i, 1, rr.description, f["wrap"])
        ws.write(row + i, 2, rr.failed, f["num"])
        ws.write(row + i, 3, rr.severity)
    row += max(len(top), 1) + 2

    ws.write(row, 0, "Regression check vs previous run", f["header"])
    ws.write(row, 1, "Detail", f["header"])
    if not alerts:
        ws.write(row + 1, 0, "No regressions detected" if meta.get("has_previous") else "No previous run for this dataset")
        row += 3
    else:
        for i, a in enumerate(alerts, 1):
            ws.write(row + i, 0, a["type"] + (f": {a['rule_id']}" if a["rule_id"] else ""))
            ws.write(row + i, 1, a["message"], f["wrap"])
        row += len(alerts) + 2

    if after is not None:
        ws.write(row, 0, "After safe automatic fixes", f["header"])
        ws.write(row, 1, "Score", f["header"])
        ws.write(row + 1, 0, "Cleaned copy")
        ws.write(row + 1, 1, round(after.score, 2), f["dec"])
        ws.write(row + 2, 0, "Remaining issues need a human decision – see sheets.", f["wrap"])


def _table(xw, name: str, df: pd.DataFrame, f, widths: dict | None = None, pct_cols: list[str] | None = None) -> None:
    df = df.reset_index(drop=True)
    df.to_excel(xw, sheet_name=name, index=False, startrow=1, header=False)
    ws = xw.sheets[name]
    for j, col in enumerate(df.columns):
        ws.write(0, j, col.replace("_", " ").capitalize(), f["header"])
        width = (widths or {}).get(col, max(12, min(40, len(col) + 4)))
        ws.set_column(j, j, width, f["pct"] if col in (pct_cols or []) else None)
    ws.freeze_panes(1, 0)
    if len(df):
        ws.autofilter(0, 0, len(df), max(len(df.columns) - 1, 0))


def _issues_sheet(xw, name: str, issues: pd.DataFrame, f, sev_fmt) -> None:
    cols = ["source_row", "column", "value", "severity", "category", "rule_id", "message", "suggested_action"]
    data = issues[cols].head(MAX_SHEET_ROWS).rename(columns=ISSUE_HEADERS)
    ws_name = name
    data.to_excel(xw, sheet_name=ws_name, index=False, startrow=1, header=False)
    ws = xw.sheets[ws_name]
    for j, col in enumerate(data.columns):
        ws.write(0, j, col, f["header"])
    for j, w in enumerate([11, 22, 28, 10, 20, 30, 42, 60]):
        ws.set_column(j, j, w)
    ws.freeze_panes(1, 0)
    if len(data):
        ws.autofilter(0, 0, len(data), len(cols) - 1)
        for sev, fmt in sev_fmt.items():
            ws.conditional_format(1, 3, len(data), 3, {"type": "cell", "criteria": "==", "value": f'"{sev}"', "format": fmt})
    else:
        ws.write(1, 0, "No issues in this category.")
    if len(issues) > MAX_SHEET_ROWS:
        ws.write(0, len(cols) + 1, f"Showing first {MAX_SHEET_ROWS:,} of {len(issues):,} – full list in the exceptions CSV.")


def _before_after_sheet(xw, f, before: ValidationResult, after: ValidationResult) -> None:
    b = before.rule_results.set_index("rule_id")[["category", "severity", "failed"]].rename(columns={"failed": "failed_before"})
    a = after.rule_results.set_index("rule_id")[["failed"]].rename(columns={"failed": "failed_after"})
    cmp = b.join(a, how="outer").fillna({"failed_before": 0, "failed_after": 0}).reset_index()
    cmp["change"] = cmp["failed_after"] - cmp["failed_before"]
    cmp = cmp[(cmp["failed_before"] > 0) | (cmp["failed_after"] > 0)].sort_values("change")
    head = pd.DataFrame(
        [
            {
                "rule_id": "OVERALL SCORE",
                "category": "",
                "severity": "",
                "failed_before": round(before.score, 2),
                "failed_after": round(after.score, 2),
                "change": round(after.score - before.score, 2),
            }
        ]
    )
    _table(xw, "Before vs After", pd.concat([head, cmp], ignore_index=True), f, widths={"rule_id": 34})
