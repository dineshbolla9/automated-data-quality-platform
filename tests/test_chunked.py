"""Chunked validation: results must match whole-frame validation, including
defects whose first occurrence is in an earlier chunk."""

import hashlib

import pandas as pd
import pytest

from dqp.cli import main as cli_main
from dqp.config import load_ruleset, ruleset_from_text
from dqp.engine import validate, validate_chunked
from dqp.io import collect_reference_keys, iter_dataset_chunks, read_dataset
from dqp.pipeline import run_file
from tests.conftest import RULESETS, frame

SPEC = """
dataset: t
primary_key: [a, b]
columns:
  a: {required: true}
  b: {required: true}
  email: {format: email, unique: true}
  n: {type: integer, min: 0, max: 10}
  kind: {allowed_values: [A, B], case_sensitive: false}
  start: {type: date}
  end: {type: date}
rules:
  - {type: row_count, min: 100, id: rows}
  - {type: compare, id: ord, left: end, operator: ">=", right: start}
  - {type: foreign_key, column: kind, reference_dataset: refs, reference_column: k}
"""

ROWS = [
    {"a": "1", "b": "x", "email": "x@example.com", "n": "5", "kind": "A", "start": "2024-01-01", "end": "2024-01-02"},
    {"a": "1", "b": "x", "email": "x@example.com", "n": "99", "kind": "C", "start": "2024-01-03", "end": "2024-01-01"},
    {"a": "", "b": "y", "email": "bad", "n": "zz", "kind": "b", "start": "2024-01-01", "end": ""},
    {"a": "2", "b": "z", "email": "y@example.com", "n": "5", "kind": "A", "start": "2024-01-01", "end": "2024-01-02"},
    {"a": "1", "b": "x", "email": "x@example.com", "n": "5", "kind": "A", "start": "2024-01-01", "end": "2024-01-02"},
]


def _assert_same(whole, chunked):
    pd.testing.assert_frame_equal(whole.issues.reset_index(drop=True), chunked.issues.reset_index(drop=True))
    pd.testing.assert_frame_equal(whole.rule_results.reset_index(drop=True), chunked.rule_results.reset_index(drop=True))
    assert chunked.score == whole.score
    assert chunked.clean_row_rate == whole.clean_row_rate
    assert chunked.rows == whole.rows
    assert chunked.passed == whole.passed


@pytest.mark.parametrize("size", [1, 2, 100])
def test_chunked_matches_whole_across_chunk_boundaries(size):
    rs = ruleset_from_text(SPEC)
    df = frame(ROWS)
    refs = {"refs": frame([{"k": "A"}, {"k": "B"}])}
    whole = validate(df, rs, refs)
    chunks = [df.iloc[i : i + size].copy() for i in range(0, len(df), size)]  # global index preserved
    chunked = validate_chunked(iter(chunks), rs, refs, chunk_size=size)
    _assert_same(whole, chunked)
    assert chunked.meta["chunked"] is True and chunked.meta["chunk_size"] == size
    # duplicate in the last chunk still points at the first occurrence row (source row 3 for row index 1)
    uniq = chunked.issues[chunked.issues["rule_id"] == "email.unique"]
    assert uniq["source_row"].tolist() == [3, 6]
    assert "first occurrence at row 2" in uniq.iloc[0]["message"]


def test_chunked_rebases_locally_indexed_chunks():
    rs = ruleset_from_text(SPEC)
    df = frame(ROWS)
    refs = {"refs": frame([{"k": "A"}, {"k": "B"}])}
    whole = validate(df, rs, refs)
    chunks = [df.iloc[i : i + 2].reset_index(drop=True).copy() for i in range(0, len(df), 2)]
    _assert_same(whole, validate_chunked(iter(chunks), rs, refs))


def test_chunked_missing_and_extra_columns_reported_once():
    rs = ruleset_from_text("dataset: t\nallow_extra_columns: false\ncolumns:\n  a: {}\n  b: {}\n")
    df = frame([{"a": "1", "z": "x"}, {"a": "2", "z": "y"}, {"a": "3", "z": "w"}])
    whole = validate(df, rs)
    chunks = [df.iloc[i : i + 1].copy() for i in range(len(df))]
    chunked = validate_chunked(iter(chunks), rs)
    _assert_same(whole, chunked)
    present = chunked.rule_results.set_index("rule_id").at["b.present", "evaluated"]
    assert present == 1


def test_iter_chunks_csv_matches_read_dataset(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("a,b\n1,x\n2,y\n3,z\n", encoding="utf-8")
    chunks = list(iter_dataset_chunks(path, chunk_size=2))
    assert [len(c) for c in chunks] == [2, 1]
    assert chunks[1].index.tolist() == [2]
    joined = pd.concat(chunks).reset_index(drop=True)
    pd.testing.assert_frame_equal(joined, read_dataset(path).frame.reset_index(drop=True), check_dtype=False)


def test_header_only_file_yields_one_empty_chunk(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("name\n", encoding="utf-8")
    chunks = list(iter_dataset_chunks(path, chunk_size=5))
    assert len(chunks) == 1 and len(chunks[0]) == 0 and list(chunks[0].columns) == ["name"]
    rs = ruleset_from_text("dataset: t\ncolumns:\n  name: {required: true}\n")
    result = validate_chunked(iter(chunks), rs)
    assert result.rows == 0 and result.issues.empty


@pytest.mark.parametrize("fmt", ["parquet", "jsonl"])
def test_chunked_parquet_and_jsonl_match_whole(tmp_path, fmt):
    df = frame(ROWS)
    path = tmp_path / f"t.{fmt}"
    if fmt == "parquet":
        df.to_parquet(path)
    else:
        df.to_json(path, orient="records", lines=True)
    rs = ruleset_from_text(SPEC)
    refs = {"refs": frame([{"k": "A"}, {"k": "B"}])}
    whole = validate(read_dataset(path).frame, rs, refs)
    chunked = validate_chunked(iter_dataset_chunks(path, chunk_size=2), rs, refs)
    _assert_same(whole, chunked)


def test_chunked_unsupported_inputs(tmp_path):
    xlsx = tmp_path / "t.xlsx"
    frame(ROWS).to_excel(xlsx, index=False)
    with pytest.raises(ValueError, match="cannot be read in chunks"):
        list(iter_dataset_chunks(xlsx, chunk_size=2))
    csv_path = tmp_path / "t.csv"
    csv_path.write_text("a\n1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="chunk_size"):
        list(iter_dataset_chunks(csv_path, chunk_size=0))


def test_demo_customers_chunked_equals_whole(demo_dir):
    rs = load_ruleset(RULESETS / "customers.yaml")
    whole = validate(read_dataset(demo_dir / "customers.csv").frame, rs)
    chunked = validate_chunked(iter_dataset_chunks(demo_dir / "customers.csv", chunk_size=777), rs, chunk_size=777)
    _assert_same(whole, chunked)
    assert not chunked.passed  # duplicate primary keys are critical, wherever they fall


def test_streaming_reference_keys_match_frame_and_fk_results(demo_dir):
    keys = collect_reference_keys(demo_dir / "customers.csv", "customer_id", chunk_size=333)
    expected = set(read_dataset(demo_dir / "customers.csv").frame["customer_id"].astype(str).str.strip())
    assert keys == expected

    rs = load_ruleset(RULESETS / "orders.yaml")
    whole_refs = {n: read_dataset(demo_dir / f"{n}.csv").frame for n in ("customers", "products")}
    fk_keys = {
        ("customers", "customer_id"): collect_reference_keys(demo_dir / "customers.csv", "customer_id", chunk_size=333),
        ("products", "product_id"): collect_reference_keys(demo_dir / "products.csv", "product_id", chunk_size=333),
    }
    whole = validate(read_dataset(demo_dir / "orders.csv").frame, rs, whole_refs)
    chunked = validate_chunked(iter_dataset_chunks(demo_dir / "orders.csv", chunk_size=999), rs, reference_keys=fk_keys)
    _assert_same(whole, chunked)
    failed = chunked.rule_results.set_index("rule_id")["failed"]
    assert failed["customer_fk"] == 25 and failed["product_fk"] == 15


def test_chunked_skipped_fk_and_empty_iterable():
    rs = ruleset_from_text(
        "dataset: t\ncolumns:\n  c: {}\nrules:\n  - {type: foreign_key, column: c, reference_dataset: other, reference_column: id}\n"
    )
    result = validate_chunked(iter([frame([{"c": "1"}, {"c": "2"}])]), rs, reference_keys={})
    assert result.rule_results.iloc[0]["description"].startswith("SKIPPED")
    empty = validate_chunked(iter([]), rs)
    assert empty.rows == 0
    assert set(empty.rule_results.loc[empty.rule_results["failed"] > 0, "rule_id"]) == {"c.present"}


def test_pipeline_chunked_run_and_cli(tmp_path, demo_dir):
    src = demo_dir / "orders.csv"
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    refs = {"customers": demo_dir / "customers.csv", "products": demo_dir / "products.csv"}
    out = run_file(src, RULESETS / "orders.yaml", tmp_path / "chunked", tmp_path / "h.sqlite", refs, chunk_size=1000)
    assert out.summary["chunked"] is True and out.summary["chunk_size"] == 1000
    assert out.summary["rows"] == 20_000
    failed = out.result.rule_results.set_index("rule_id")["failed"]
    assert failed["customer_fk"] == 25 and failed["product_fk"] == 15
    assert (out.output_dir / "exceptions.csv").exists() and (out.output_dir / "summary.json").exists()
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before

    whole = run_file(src, RULESETS / "orders.yaml", tmp_path / "whole", None, refs)
    pd.testing.assert_frame_equal(out.result.issues.reset_index(drop=True), whole.result.issues.reset_index(drop=True))

    rc = cli_main(
        ["validate", str(src), "--ruleset", str(RULESETS / "orders.yaml"), "--output", str(tmp_path / "cli"), "--no-history", "--chunk-size", "5000"]
        + [item for name, p in refs.items() for item in ("--ref", f"{name}={p}")]
    )
    assert rc == 0


def test_pipeline_chunked_rejects_clean_and_polars(tmp_path):
    csv_path = tmp_path / "t.csv"
    csv_path.write_text("a\n1\n", encoding="utf-8")
    rs_path = tmp_path / "t.yaml"
    rs_path.write_text("dataset: t\ncolumns:\n  a: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not support --clean"):
        run_file(csv_path, rs_path, tmp_path / "o1", None, clean=True, chunk_size=10)
    with pytest.raises(ValueError, match="polars"):
        run_file(csv_path, rs_path, tmp_path / "o2", None, engine="polars", chunk_size=10)
    xlsx_path = tmp_path / "t.xlsx"
    frame([{"a": "1"}]).to_excel(xlsx_path, index=False)
    with pytest.raises(ValueError, match="cannot be validated chunked"):
        run_file(xlsx_path, rs_path, tmp_path / "o3", None, chunk_size=10)
