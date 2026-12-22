"""User-supplied `pattern:` rules must be validated at load time and bounded at run time."""

import time

import pandas as pd
import pytest
from pydantic import ValidationError

import dqp.engine as engine
from dqp.config import MAX_PATTERN_LENGTH, ruleset_from_text
from dqp.engine import PatternTooSlowError, _matches_user_pattern, validate

# `(a|aa)+$` backtracks exponentially on "aaaa...!" and is reliably cut off by the regex package timeout.
EVIL = r"(a|aa)+$"
EVIL_VALUE = "a" * 45 + "!"


def _ruleset(pattern: str):
    return ruleset_from_text(f"dataset: t\ncolumns:\n  code:\n    pattern: '{pattern}'\n")


def test_valid_pattern_still_works():
    text = pd.Series(["C1234567", "X12", None, "C99999999"])
    assert _matches_user_pattern(text, r"^C\d{6,8}$").tolist() == [True, False, False, True]


def test_invalid_regex_rejected_at_load():
    with pytest.raises(ValidationError, match="not a valid regular expression"):
        _ruleset("(unclosed")


def test_overlong_pattern_rejected_at_load():
    with pytest.raises(ValidationError, match="limit"):
        _ruleset("a" * (MAX_PATTERN_LENGTH + 1))


def test_catastrophic_pattern_is_stopped_not_hung(monkeypatch):
    monkeypatch.setattr(engine, "PATTERN_VALUE_TIMEOUT_SECONDS", 0.2)
    started = time.monotonic()
    with pytest.raises(PatternTooSlowError, match="catastrophic backtracking"):
        _matches_user_pattern(pd.Series([EVIL_VALUE]), EVIL)
    assert time.monotonic() - started < 3


def test_total_budget_is_enforced(monkeypatch):
    monkeypatch.setattr(engine, "PATTERN_RULE_BUDGET_SECONDS", 0.0)
    monkeypatch.setattr(engine, "PATTERN_BUDGET_PER_VALUE_SECONDS", 0.0)
    with pytest.raises(PatternTooSlowError, match="used more than"):
        _matches_user_pattern(pd.Series(["abc"]), r"^abc$")


def test_budget_grows_with_the_number_of_values(monkeypatch):
    # No fixed allowance at all: only the per-value allowance keeps a large, well-behaved column from being rejected.
    monkeypatch.setattr(engine, "PATTERN_RULE_BUDGET_SECONDS", 0.0)
    monkeypatch.setattr(engine, "PATTERN_BUDGET_PER_VALUE_SECONDS", 1.0)
    text = pd.Series([f"C{i:07d}" for i in range(2000)])
    assert _matches_user_pattern(text, r"^C\d{7}$").all()


def test_end_to_end_validate_flags_bad_values():
    rs = _ruleset(r"^C\d{3}$")
    df = pd.DataFrame({"code": ["C123", "bad", "C45"]}, dtype="string")
    result = validate(df, rs, {})
    bad = result.issues[result.issues["rule_id"] == "code.format"]
    assert sorted(bad["source_row"]) == [3, 4]  # spreadsheet rows: the header is row 1
