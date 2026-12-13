"""IBAN format: structure plus mod-97 checksum (issue #2).

Valid values are the published example IBANs from the ISO 13616 registry
examples / national banking association documentation, not real accounts.
"""

import pandas as pd
import pytest

from dqp.config import ruleset_from_text
from dqp.engine import _iban_valid, validate

PUBLISHED_EXAMPLES = [
    "GB82 WEST 1234 5698 7654 32",
    "DE89 3704 0044 0532 0130 00",
    "FR14 2004 1010 0505 0001 3M02 606",
    "NL91 ABNA 0417 1643 00",
    "BE68 5390 0754 7034",
]


@pytest.mark.parametrize("iban", PUBLISHED_EXAMPLES)
def test_published_examples_pass(iban):
    assert _iban_valid(iban.replace(" ", ""))


@pytest.mark.parametrize(
    "iban",
    [
        "GB83WEST12345698765432",  # wrong check digits
        "GB82WEST12345698765433",  # one digit changed
        "GB82WEST12345698765423",  # adjacent digits swapped
        "GB82",  # too short
        "1282WEST12345698765432",  # country code not letters
        "GB82WEST1234569876543!",  # illegal character
    ],
)
def test_invalid_values_fail(iban):
    assert not _iban_valid(iban)


def test_engine_normalises_spaces_and_case_and_skips_nulls():
    spec = ruleset_from_text("dataset: t\ncolumns:\n  acct: {format: iban}\n")
    df = pd.DataFrame({"acct": ["gb82 west 1234 5698 7654 32", "DE89370400440532013000", "", "GB83WEST12345698765432"]})
    result = validate(df, spec)
    row = result.rule_results.set_index("rule_id").loc["acct.format"]
    assert row["evaluated"] == 3
    assert row["failed"] == 1
    assert result.issues.loc[result.issues["rule_id"] == "acct.format", "source_row"].tolist() == [5]  # spreadsheet row: header is row 1
