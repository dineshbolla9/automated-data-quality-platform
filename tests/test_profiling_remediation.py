import pandas as pd

from dqp.config import ruleset_from_text
from dqp.engine import validate
from dqp.io import read_dataset
from dqp.profiling import profile_dataframe, suggest_ruleset
from dqp.remediation import remediate
from tests.conftest import frame


def test_profile_infers_types_and_keys(demo_dir):
    data = read_dataset(demo_dir / "products.csv")
    overview, cols = profile_dataframe(data.frame)
    types = dict(zip(cols["column"], cols["inferred_type"], strict=True))
    assert types["unit_price"] == "float"
    assert types["active"] == "boolean"
    assert overview["candidate_keys"][0] == "product_id"
    assert overview["exact_duplicate_rows"] == 0


def test_profile_counts():
    df = frame([{"a": "1", "b": "x"}, {"a": "", "b": "x"}, {"a": "3", "b": " y"}])
    _, cols = profile_dataframe(df)
    a = cols.set_index("column").loc["a"]
    assert a.null_count == 1 and a.inferred_type == "integer"
    assert cols.set_index("column").loc["b"].leading_trailing_space == 1


def test_suggested_ruleset_is_loadable(demo_dir):
    data = read_dataset(demo_dir / "orders.csv")
    overview, cols = profile_dataframe(data.frame)
    rs = ruleset_from_text(suggest_ruleset("orders", overview, cols))
    assert rs.columns["order_date"].type == "date"
    assert rs.columns["status"].allowed_values is not None


RS = ruleset_from_text("""
dataset: t
columns:
  seg: {allowed_values: [Consumer, Enterprise]}
  email: {format: email}
  pc: {format: uk_postcode}
""")


def test_remediation_applies_only_safe_fixes_and_never_mutates_input():
    df = frame(
        [
            {"seg": " consumer", "email": "A@EXAMPLE.COM", "pc": "gu27xh"},
            {"seg": "VIP", "email": "bad", "pc": "12345"},
            {"seg": " consumer", "email": "A@EXAMPLE.COM", "pc": "gu27xh"},
        ]
    )
    original = df.copy()
    clean, log = remediate(df, RS)
    pd.testing.assert_frame_equal(df, original)  # input untouched
    assert clean.iloc[0].tolist() == ["Consumer", "a@example.com", "GU2 7XH"]
    assert clean.iloc[1].tolist() == ["VIP", "bad", "12345"]  # ambiguous values are left for a human
    assert len(clean) == 2  # exact duplicate removed (after trimming)
    assert set(log["fix"]) >= {"standardise category", "lower-case email", "normalise postcode", "remove exact duplicate row"}


def test_before_after_validation_improves(demo_dir, ruleset):
    data = read_dataset(demo_dir / "customers.csv")
    rs = ruleset("customers")
    before = validate(data.frame, rs)
    clean, _ = remediate(data.frame, rs)
    after = validate(clean.reset_index(drop=True), rs)
    assert after.score > before.score
    fails = after.rule_results.set_index("rule_id")["failed"]
    assert fails["dataset.duplicate_rows"] == 0
    assert fails["segment.allowed_values"] == 10  # the 10 'VIP' values remain; case variants were fixed
