"""Pipeline outputs: Excel report content, history/regression, input safety, I/O formats."""

import hashlib
import shutil

import pandas as pd
import pytest
from openpyxl import load_workbook

from dqp.history import HistoryStore, regression_check
from dqp.io import read_dataset, write_dataframe
from dqp.pipeline import run_file, run_manifest
from tests.conftest import RULESETS

EXPECTED_SHEETS = [
    "Executive Summary",
    "Rule Results",
    "Missing Values",
    "Duplicate Records",
    "Invalid Formats",
    "Schema Violations",
    "Business Rules",
    "All Exceptions",
    "Column Profile",
    "Cleaning Log",
    "Before vs After",
    "Quality History",
]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_excel_report_contents(demo_dir, tmp_path):
    src = demo_dir / "orders.csv"
    before = sha(src)
    out = run_file(
        src,
        RULESETS / "orders.yaml",
        tmp_path / "out",
        tmp_path / "h.sqlite",
        {"customers": demo_dir / "customers.csv", "products": demo_dir / "products.csv"},
        clean=True,
    )
    assert sha(src) == before  # the original dataset is never modified
    wb = load_workbook(out.report_path, read_only=True)
    assert wb.sheetnames == EXPECTED_SHEETS
    summary = {r[0]: r[1] for r in wb["Executive Summary"].iter_rows(values_only=True) if r and r[0]}
    assert summary["Source SHA-256"] == before
    assert summary["Original file"].startswith("read only")
    # every issue appears in All Exceptions with its source row, severity and action
    rows = list(wb["All Exceptions"].iter_rows(values_only=True))
    header, body = rows[0], rows[1:]
    assert header[:4] == ("Source row", "Column", "Value", "Severity") and header[-1] == "Suggested corrective action"
    assert len(body) == len(out.result.issues)
    assert {r[0] for r in body} == set(out.result.issues["source_row"])
    biz = list(wb["Business Rules"].iter_rows(values_only=True))[1:]
    assert len(biz) == int(out.result.issues["category"].isin(["Business rule", "Referential integrity"]).sum())
    assert (out.output_dir / "exceptions.csv").exists() and (out.output_dir / "summary.json").exists()
    assert out.cleaned_path.exists() and out.cleaned_path.parent == out.output_dir


def test_regression_detected_when_quality_degrades(demo_dir, tmp_path):
    hist = tmp_path / "h.sqlite"
    clean_file = tmp_path / "products.csv"
    shutil.copy(demo_dir / "products.csv", clean_file)
    first = run_file(clean_file, RULESETS / "products.yaml", tmp_path / "out", hist)
    assert first.alerts == []
    df = pd.read_csv(clean_file, dtype=str, keep_default_na=False)
    df.loc[:9, "unit_price"] = "-1"
    df.loc[10:14, "category"] = "Toys"
    bad_file = tmp_path / "products_v2.csv"
    df.to_csv(bad_file, index=False)
    second = run_file(bad_file, RULESETS / "products.yaml", tmp_path / "out", hist)
    kinds = {(a["type"], a["rule_id"]) for a in second.alerts}
    assert ("score_drop", "") in kinds
    assert ("newly_failing", "unit_price.range") in kinds
    assert ("newly_failing", "category.allowed_values") in kinds
    assert len(HistoryStore(hist).runs("products")) == 2
    assert regression_check(HistoryStore(hist), "products", first.run_id) == []


def test_manifest_batch(demo_dir, tmp_path):
    manifest = tmp_path / "m.yaml"
    manifest.write_text(
        "datasets:\n"
        + "".join(
            f"  - {{name: {n}, path: {demo_dir / (n + '.csv')}, ruleset: {RULESETS / (n + '.yaml')}}}\n" for n in ("customers", "products", "orders")
        )
    )
    outs = run_manifest(manifest, tmp_path / "out", tmp_path / "h.sqlite", base_dir=tmp_path)
    by_name = {o.dataset: o for o in outs}
    fk = by_name["orders"].result.rule_results.set_index("rule_id")
    assert fk.at["customer_fk", "failed"] == 25 and fk.at["product_fk", "failed"] == 15


def test_write_refuses_overwrite(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a\n1\n")
    with pytest.raises(FileExistsError):
        write_dataframe(pd.DataFrame({"a": [2]}), p)
    assert p.read_text() == "a\n1\n"


@pytest.mark.parametrize("fmt", ["xlsx", "parquet", "jsonl", "tsv"])
def test_readers_agree(demo_dir, tmp_path, fmt):
    base = read_dataset(demo_dir / "products.csv").frame
    p = tmp_path / f"products.{fmt}"
    if fmt == "xlsx":
        base.to_excel(p, index=False)
    elif fmt == "parquet":
        base.to_parquet(p)
    elif fmt == "jsonl":
        base.to_json(p, orient="records", lines=True)
    else:
        base.to_csv(p, sep="\t", index=False)
    got = read_dataset(p).frame
    pd.testing.assert_frame_equal(got.reset_index(drop=True), base, check_dtype=False)


def test_polars_engine_matches_pandas(demo_dir):
    a = read_dataset(demo_dir / "orders.csv", engine="pandas").frame
    b = read_dataset(demo_dir / "orders.csv", engine="polars").frame
    pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_unsupported_and_missing_files(tmp_path):
    with pytest.raises(ValueError):
        read_dataset(tmp_path / "x.docx")
    with pytest.raises(FileNotFoundError):
        read_dataset(tmp_path / "missing.csv")


def test_excel_report_writes_cell_text_as_text_not_formulas(tmp_path):
    """A value such as =HYPERLINK(...) in the data must reach the report as text (no formula injection)."""
    (tmp_path / "in").mkdir()
    src = tmp_path / "in" / "people.csv"
    pd.DataFrame({"id": ["1", "2"], "email": ['=HYPERLINK("http://example.invalid","x")', "a@example.com"]}).to_csv(src, index=False)
    rules = tmp_path / "people.yaml"
    rules.write_text("dataset: people\ncolumns:\n  id: {type: integer, required: true}\n  email: {format: email}\n", encoding="utf-8")
    out = run_file(src, rules, tmp_path / "out")
    wb = load_workbook(out.report_path)
    cells = [c for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str) and "HYPERLINK" in c.value]
    assert cells, "the bad value should appear in the report"
    assert all(c.data_type != "f" for c in cells)
