"""Streamlit UI for the Automated Data Quality Platform.

Run:  streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import replace
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dqp.config import load_ruleset, ruleset_from_text
from dqp.history import HistoryStore
from dqp.io import SUPPORTED, read_dataset
from dqp.pipeline import run_one
from dqp.profiling import profile_dataframe

ROOT = Path(__file__).resolve().parents[1]
RULESET_DIR = Path(os.getenv("DQP_RULESET_DIR", ROOT / "rulesets"))
DEMO_DIR = Path(os.getenv("DQP_DEMO_DIR", ROOT / "data" / "demo"))
OUTPUT_DIR = Path(os.getenv("DQP_OUTPUT_DIR", ROOT / "reports"))
HISTORY_DB = Path(os.getenv("DQP_HISTORY_DB", ROOT / "data" / "dq_history.sqlite"))
BLUE, ORANGE, GRID = "#257de0", "#f47230", "#e6e6e6"
SEV_ORDER = ["critical", "high", "medium", "low"]

st.set_page_config(page_title="Data Quality Platform", layout="wide")
st.markdown("<style>.block-container{padding-top:1.6rem}</style>", unsafe_allow_html=True)


def bar(labels, values, color=BLUE, fmt="{:,.0f}", height=260, x_range=None):
    fig = go.Figure(
        go.Bar(
            x=values,
            y=labels,
            orientation="h",
            marker={"color": color, "cornerradius": 4},
            text=[fmt.format(v) for v in values],
            textposition="outside",
            cliponaxis=False,
        )
    )
    fig.update_layout(template="simple_white", height=height, margin={"l": 10, "r": 40, "t": 10, "b": 10}, showlegend=False)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, range=x_range)
    return fig


rulesets = {p.stem: p for p in sorted(RULESET_DIR.glob("*.yaml")) if not p.stem.endswith("manifest")}
if not (DEMO_DIR.exists() and any(DEMO_DIR.glob("*.csv"))):
    # Hosted deployments (e.g. Streamlit Community Cloud) start from a clean checkout with no
    # generated data, so build the synthetic demo datasets on first load.
    from dqp.demo_data import generate

    generate(DEMO_DIR)
demo_files = {p.stem: p for p in sorted(DEMO_DIR.glob("*.csv"))} if DEMO_DIR.exists() else {}

with st.sidebar:
    st.header("Dataset")
    source = st.radio("Source", ["Demo dataset (synthetic)", "Upload a file"], index=0 if demo_files else 1)
    upload = None
    demo_choice = None
    if source.startswith("Demo"):
        if not demo_files:
            st.warning("No demo data. Run `dqp demo` first.")
        else:
            demo_choice = st.selectbox(
                "Demo dataset", list(demo_files), index=list(demo_files).index("customers") if "customers" in demo_files else 0
            )
    else:
        upload = st.file_uploader("CSV, TSV, XLSX, Parquet, JSON", type=[s.lstrip(".") for s in SUPPORTED])

    st.header("Rules")
    mode = st.radio("Ruleset", ["Server ruleset", "Upload YAML", "Profile only"])
    rs = None
    if mode == "Server ruleset":
        default = list(rulesets).index(demo_choice) if demo_choice in rulesets else 0
        name = st.selectbox("Ruleset", list(rulesets), index=default)
        rs = load_ruleset(rulesets[name])
    elif mode == "Upload YAML":
        yaml_file = st.file_uploader("Ruleset YAML", type=["yaml", "yml"])
        if yaml_file:
            try:
                rs = ruleset_from_text(yaml_file.getvalue().decode("utf-8"))
            except Exception as exc:
                st.error(f"Invalid ruleset: {exc}")
    clean = st.checkbox("Also produce a cleaned copy (safe fixes only)", value=True)
    run = st.button("Run validation", type="primary", use_container_width=True)
    st.caption("Original files are never modified. Outputs are written to a separate run folder.")

st.title("Automated Data Quality Platform")
st.caption("Profiling · configurable validation (Pandera + vectorised rules) · Excel exception reports · quality history")

if run:
    tmp_path = None
    try:
        if upload is not None:
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(upload.name).suffix) as tmp:
                tmp.write(upload.getvalue())
                tmp_path = Path(tmp.name)
            data = read_dataset(tmp_path, Path(upload.name).stem)
            data = replace(data, path=Path(Path(upload.name).name))
        elif demo_choice:
            data = read_dataset(demo_files[demo_choice], demo_choice)
        else:
            st.warning("Choose a dataset first.")
            st.stop()
        st.session_state["data"] = data
        if rs is not None:
            refs = {n: read_dataset(p, n).frame for n, p in demo_files.items() if n != data.name} if demo_files else {}
            with st.spinner("Validating..."):
                st.session_state["out"] = run_one(data, rs, OUTPUT_DIR, HistoryStore(HISTORY_DB), refs, clean, ruleset_label=rs.dataset)
        else:
            st.session_state.pop("out", None)
    finally:
        if tmp_path:
            tmp_path.unlink(missing_ok=True)

data = st.session_state.get("data")
out = st.session_state.get("out")
if data is None:
    st.info("Choose a dataset and a ruleset in the sidebar, then **Run validation**.")
    st.stop()

tabs = st.tabs(["Quality summary", "Issues", "Rule results", "Profile", "Before vs after", "History"])

with tabs[0]:
    if out is None:
        st.info("Profile-only mode: no ruleset applied. See the Profile tab.")
    else:
        s = out.summary
        c = st.columns(5)
        c[0].metric("Quality score", f"{s['score']:.2f}")
        c[1].metric("Status", "PASS" if s["passed"] else "FAIL")
        c[2].metric("Rows", f"{s['rows']:,}")
        c[3].metric("Rows with no issues", f"{s['clean_row_rate']:.1%}")
        c[4].metric("Issues", f"{s['issues_total']:,}")
        st.caption(
            f"Score = severity-weighted mean of rule pass rates; threshold {s['pass_threshold']}, and any failed critical rule "
            f"fails the dataset. Run {out.run_id} · source SHA-256 {s['source_sha256'][:16]}…"
        )
        left, right = st.columns(2)
        with left:
            st.subheader("Score by quality dimension")
            dims = s["dimension_scores"]
            lo = max(0.0, min(dims.values()) - 2) if dims else 0
            st.plotly_chart(bar([k.capitalize() for k in dims], list(dims.values()), fmt="{:.2f}", x_range=[lo, 100.5]), use_container_width=True)
        with right:
            st.subheader("Issues by category")
            cats = pd.Series(s["issues_by_category"]).sort_values(ascending=False)
            if len(cats):
                st.plotly_chart(bar(cats.index.tolist(), cats.values.tolist(), color=ORANGE), use_container_width=True)
            else:
                st.success("No issues found.")
        if s["regression_alerts"]:
            st.subheader("Regression alerts vs previous run")
            st.dataframe(pd.DataFrame(s["regression_alerts"]), use_container_width=True, hide_index=True)
        d1, d2, d3 = st.columns(3)
        d1.download_button(
            "Download Excel report",
            out.report_path.read_bytes(),
            file_name=f"dq_report_{out.dataset}_{out.run_id}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        d2.download_button(
            "Download exceptions CSV",
            (out.output_dir / "exceptions.csv").read_bytes(),
            file_name=f"exceptions_{out.run_id}.csv",
            mime="text/csv",
            use_container_width=True,
        )
        if out.cleaned_path:
            d3.download_button(
                "Download cleaned copy", out.cleaned_path.read_bytes(), file_name=out.cleaned_path.name, mime="text/csv", use_container_width=True
            )

with tabs[1]:
    if out is not None:
        issues = out.result.issues
        f1, f2, f3 = st.columns(3)
        sev = f1.multiselect("Severity", SEV_ORDER, default=[])
        cat = f2.multiselect("Category", sorted(issues["category"].unique()))
        col = f3.multiselect("Column", sorted(issues["column"].unique()))
        view = issues
        if sev:
            view = view[view["severity"].isin(sev)]
        if cat:
            view = view[view["category"].isin(cat)]
        if col:
            view = view[view["column"].isin(col)]
        st.caption(f"{len(view):,} of {len(issues):,} issues · source row = {out.result.row_reference}")
        st.dataframe(view.drop(columns=["dimension", "rule_type"]), use_container_width=True, hide_index=True, height=520)

with tabs[2]:
    if out is not None:
        rr = out.result.rule_results.sort_values(["failed", "severity"], ascending=[False, True])
        st.dataframe(
            rr,
            use_container_width=True,
            hide_index=True,
            height=560,
            column_config={"pass_rate": st.column_config.ProgressColumn("Pass rate", format="percent", min_value=0, max_value=1)},
        )

with tabs[3]:
    overview, cols = profile_dataframe(data.frame)
    c = st.columns(4)
    c[0].metric("Rows", f"{overview['rows']:,}")
    c[1].metric("Columns", overview["columns"])
    c[2].metric("Exact duplicate rows", f"{overview['exact_duplicate_rows']:,}")
    c[3].metric("Missing cells", f"{overview['cells_missing_pct']:.1%}")
    st.caption(f"Candidate keys (unique, never empty): {', '.join(overview['candidate_keys']) or 'none'}")
    st.dataframe(
        cols.drop(columns=["categories"]),
        use_container_width=True,
        hide_index=True,
        column_config={
            "null_pct": st.column_config.NumberColumn("Null %", format="percent"),
            "unique_pct": st.column_config.NumberColumn("Unique %", format="percent"),
        },
    )

with tabs[4]:
    if out is not None and out.after is not None:
        c = st.columns(3)
        c[0].metric("Score before", f"{out.result.score:.2f}")
        c[1].metric("Score after safe fixes", f"{out.after.score:.2f}", delta=f"{out.after.score - out.result.score:+.2f}")
        c[2].metric("Changes applied", f"{out.summary['after_cleaning']['changes_applied']:,}")
        b = out.result.rule_results.set_index("rule_id")["failed"].rename("failed_before")
        a = out.after.rule_results.set_index("rule_id")["failed"].rename("failed_after")
        cmp = pd.concat([b, a], axis=1).fillna(0).astype(int)
        cmp = cmp[(cmp.failed_before > 0) | (cmp.failed_after > 0)].assign(change=lambda d: d.failed_after - d.failed_before)
        st.dataframe(cmp.sort_values("change").reset_index(), use_container_width=True, hide_index=True)
        st.caption(
            "Only unambiguous fixes are automatic (trim, case standardisation, postcode spacing, exact duplicates). "
            "Everything else needs a human decision and stays in the report."
        )
    else:
        st.info("Run validation with 'cleaned copy' enabled to compare before and after.")

with tabs[5]:
    if HISTORY_DB.exists():
        runs = HistoryStore(HISTORY_DB).runs(out.dataset if out else None)
        if len(runs):
            runs = runs.sort_values("started_at")
            fig = go.Figure(go.Scatter(x=runs["started_at"], y=runs["score"], mode="lines+markers", line={"color": BLUE, "width": 2}))
            fig.update_layout(template="simple_white", height=280, margin={"l": 10, "r": 10, "t": 10, "b": 10}, yaxis_title="Quality score")
            fig.update_yaxes(showgrid=True, gridcolor=GRID)
            st.subheader(f"Quality score by run – {out.dataset if out else 'all datasets'}")
            st.plotly_chart(fig, use_container_width=True)
            cols = [
                "started_at",
                "run_id",
                "rows",
                "score",
                "clean_row_rate",
                "passed",
                "issues_total",
                "issues_critical",
                "issues_high",
                "seconds",
                "source_file",
                "source_sha256",
            ]
            st.dataframe(runs.sort_values("started_at", ascending=False)[[c for c in cols if c in runs]], use_container_width=True, hide_index=True)
    else:
        st.info("No history yet.")
