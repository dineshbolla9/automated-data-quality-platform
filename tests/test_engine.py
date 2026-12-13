"""Engine tests. The headline test measures precision and recall against the
injected defects recorded by the synthetic data generator."""

import pandas as pd
import pytest

from dqp.config import ruleset_from_text
from dqp.engine import validate
from dqp.io import read_dataset
from tests.conftest import frame


def _run_demo(demo_dir, ruleset, name):
    data = {n: read_dataset(demo_dir / f"{n}.csv", n) for n in ("customers", "products", "orders")}
    return validate(data[name].frame, ruleset(name), {n: d.frame for n, d in data.items()})


@pytest.mark.parametrize("name", ["customers", "orders", "products"])
def test_detects_exactly_the_injected_defects(demo_dir, truth, ruleset, name):
    result = _run_demo(demo_dir, ruleset, name)
    found = {rid: set(g["source_row"]) for rid, g in result.issues.groupby("rule_id")}
    expected = {rid: set(rows) for rid, rows in truth[name].items()}
    assert found.keys() == expected.keys()
    for rid in expected:
        assert found[rid] == expected[rid], rid  # 100% precision and recall per rule


def test_score_and_status(demo_dir, ruleset):
    r = _run_demo(demo_dir, ruleset, "customers")
    assert 0 <= r.score <= 100
    assert not r.passed  # duplicate primary keys are a critical failure
    assert r.summary()["critical_rule_failed"]
    clean = _run_demo(demo_dir, ruleset, "products")
    assert clean.passed and clean.score == 100 and clean.issues.empty


def test_category_suggestion_names_canonical_value(demo_dir, ruleset):
    r = _run_demo(demo_dir, ruleset, "orders")
    status = r.issues[r.issues["rule_id"] == "status.allowed_values"]
    assert (status["suggested_action"] == "Standardise to 'Shipped' (case/whitespace variant).").all()


SPEC = """
dataset: t
primary_key: [id]
columns:
  id: {required: true}
  email: {format: email}
  n: {type: integer, min: 0, max: 10}
  d: {type: date, min_date: "2000-01-01", not_in_future: true}
  flag: {type: boolean}
  kind: {allowed_values: [A, B], case_sensitive: false}
rules:
  - {type: row_count, min: 1, id: rows}
"""


@pytest.mark.parametrize(
    ("override", "rule_id"),
    [
        ({"email": "a@b"}, "email.format"),
        ({"email": "a b@c.com"}, "email.format"),
        ({"n": "1.5"}, "n.type"),
        ({"n": "11"}, "n.range"),
        ({"n": "-1"}, "n.range"),
        ({"d": "1999-12-31"}, "d.date_range"),
        ({"d": "2999-01-01"}, "d.date_range"),
        ({"d": "31/12/2020"}, "d.type"),
        ({"flag": "maybe"}, "flag.type"),
        ({"kind": "C"}, "kind.allowed_values"),
        ({"id": ""}, "id.required"),
    ],
)
def test_individual_checks(override, rule_id):
    good = {"id": "1", "email": "x@example.com", "n": "5", "d": "2020-01-01", "flag": "yes", "kind": "a"}
    df = frame([good, {**good, "id": "2", **override}])
    r = validate(df, ruleset_from_text(SPEC))
    assert set(r.issues["rule_id"]) == {rule_id}
    assert r.issues["source_row"].tolist() == [3]  # second data row = spreadsheet row 3


def test_valid_values_pass():
    good = {"id": "1", "email": "x.y+z@example.co.uk", "n": "0", "d": "2000-01-01", "flag": "FALSE", "kind": "B"}
    r = validate(frame([good]), ruleset_from_text(SPEC))
    assert r.issues.empty and r.score == 100


def test_missing_and_extra_columns():
    rs = ruleset_from_text("dataset: t\nallow_extra_columns: false\ncolumns:\n  a: {}\n  b: {}\n")
    r = validate(frame([{"a": "1", "z": "x"}]), rs)
    rules = set(r.rule_results.loc[r.rule_results["failed"] > 0, "rule_id"])
    assert {"b.present", "z.unexpected"} <= rules
    assert not r.passed


def test_foreign_key_without_reference_is_reported_as_skipped():
    rs = ruleset_from_text(
        "dataset: t\ncolumns:\n  c: {}\nrules:\n  - {type: foreign_key, column: c, reference_dataset: other, reference_column: id}\n"
    )
    r = validate(frame([{"c": "1"}]), rs)
    assert r.rule_results.iloc[0]["description"].startswith("SKIPPED")


def test_composite_key_and_null_tokens():
    rs = ruleset_from_text("dataset: t\nprimary_key: [a, b]\nnull_values: ['', '?']\ncolumns:\n  a: {}\n  b: {}\n")
    r = validate(frame([{"a": "1", "b": "x"}, {"a": "1", "b": "x"}, {"a": "1", "b": "?"}]), rs)
    assert set(r.issues["rule_id"]) == {"primary_key", "dataset.duplicate_rows", "b.required"}


def test_empty_dataframe_and_unicode():
    rs = ruleset_from_text("dataset: t\ncolumns:\n  name: {required: true, max_length: 5}\n")
    empty = validate(pd.DataFrame({"name": pd.Series([], dtype=object)}), rs)
    assert empty.rows == 0 and empty.score == 100
    r = validate(frame([{"name": "Zoë"}, {"name": "日本語テキスト"}]), rs)
    assert r.issues["rule_id"].tolist() == ["name.length"]


def test_conditional_and_compare_rules():
    rs = ruleset_from_text("""
dataset: t
columns:
  status: {}
  reason: {}
  start: {type: date}
  end: {type: date}
rules:
  - {type: conditional_required, id: c, when_column: status, when_values: [Closed], then_required: [reason]}
  - {type: compare, id: order, left: end, operator: ">=", right: start}
""")
    df = frame(
        [
            {"status": "Closed", "reason": "", "start": "2024-01-02", "end": "2024-01-01"},
            {"status": "Open", "reason": "", "start": "2024-01-01", "end": ""},
        ]
    )
    r = validate(df, rs)
    assert sorted(r.issues["rule_id"]) == ["c.reason", "order"]


IBAN_SPEC = """
dataset: t
columns:
  id: {required: true}
  iban: {format: iban}
"""

PUBLISHED_IBANS = [
    "GB82 WEST 1234 5698 7654 32",
    "DE89370400440532013000",
    "fr1420041010050500013m02606",
    "NL91 ABNA 0417 1643 00",
    "ES9121000418450200051332",
]


def test_valid_published_ibans_pass_with_spaces_and_case_ignored():
    df = frame([{"id": str(i), "iban": value} for i, value in enumerate(PUBLISHED_IBANS)])
    r = validate(df, ruleset_from_text(IBAN_SPEC))
    assert r.issues.empty


@pytest.mark.parametrize(
    "bad",
    [
        "GB82 WEST 1234 5698 7654 33",  # check digits wrong
        "DE89 3704 0044 0532 0130",  # a digit dropped
        "GB82WEST12345698765432X",  # extra character
        "1234567890123456",  # no country prefix
        "GB82-WEST-1234-5698-7654-32",  # wrong separators
        "ABC",
    ],
)
def test_invalid_ibans_are_flagged(bad):
    good = {"id": "1", "iban": "GB82 WEST 1234 5698 7654 32"}
    r = validate(frame([good, {"id": "2", "iban": bad}]), ruleset_from_text(IBAN_SPEC))
    assert set(r.issues["rule_id"]) == {"iban.format"}
    assert r.issues["source_row"].tolist() == [3]


def test_empty_iban_is_left_to_the_required_rule():
    r = validate(frame([{"id": "1", "iban": ""}]), ruleset_from_text(IBAN_SPEC))
    assert r.issues.empty
