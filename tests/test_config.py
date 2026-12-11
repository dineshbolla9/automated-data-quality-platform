import pytest
from pydantic import ValidationError

from dqp.config import RuleSet, load_ruleset, ruleset_from_text
from tests.conftest import RULESETS


@pytest.mark.parametrize("path", sorted(p for p in RULESETS.glob("*.yaml") if "manifest" not in p.name))
def test_shipped_rulesets_are_valid(path):
    assert isinstance(load_ruleset(path), RuleSet)


def test_unknown_keys_are_rejected():
    with pytest.raises(ValidationError):
        ruleset_from_text("dataset: x\ncolumns:\n  a: {requird: true}\n")


def test_rules_must_reference_declared_columns():
    with pytest.raises(ValidationError, match="not declared"):
        ruleset_from_text("dataset: x\ncolumns:\n  a: {}\nrules:\n  - {type: compare, left: a, operator: '<', right: b}\n")


def test_threshold_range():
    with pytest.raises(ValidationError):
        ruleset_from_text("dataset: x\npass_threshold: 120\n")


def test_non_mapping_yaml_rejected():
    with pytest.raises(ValueError):
        ruleset_from_text("- just a list")
