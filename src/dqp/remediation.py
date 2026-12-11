"""Safe, deterministic remediation that produces a *separate* cleaned copy.

Only fixes whose correct value is unambiguous are applied automatically:

* trim leading/trailing whitespace;
* standardise category values that differ from an allowed value only by
  case/whitespace (e.g. ' consumer' -> 'Consumer');
* lower-case email addresses;
* upper-case and normalise spacing of UK postcodes;
* remove exact duplicate rows (keeping the first).

Everything else (missing values, invalid formats, broken references,
business-rule failures) needs a human decision and is left in place and
reported. Every change is logged with its source row, old and new value.
The original file is never modified.
"""

from __future__ import annotations

import pandas as pd

from dqp.config import RuleSet
from dqp.engine import FORMATS


def remediate(df: pd.DataFrame, rs: RuleSet, row_offset: int = 2) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (cleaned copy, change log). `df` itself is not modified."""
    clean = df.copy()
    changes: list[pd.DataFrame] = []

    def log(mask: pd.Series, column: str, old: pd.Series, new: pd.Series, fix: str) -> None:
        if mask.any():
            changes.append(
                pd.DataFrame(
                    {
                        "source_row": mask[mask].index.to_numpy() + row_offset,
                        "column": column,
                        "old_value": old[mask].to_numpy(),
                        "new_value": new[mask].to_numpy(),
                        "fix": fix,
                    }
                )
            )

    for col in clean.columns:
        before = clean[col]
        after = before.str.strip()
        log(before != after, col, before, after, "trim whitespace")
        clean[col] = after

    for name, spec in rs.columns.items():
        if name not in clean.columns:
            continue
        before = clean[name]
        if spec.allowed_values is not None:
            canonical = {str(v).lower(): str(v) for v in spec.allowed_values}
            mapped = before.str.lower().map(canonical)
            mask = mapped.notna() & (mapped != before)
            after = before.where(~mask, mapped)
            log(mask, name, before, after, "standardise category")
            clean[name] = after
        elif spec.format == "email":
            after = before.str.lower()
            log(before != after, name, before, after, "lower-case email")
            clean[name] = after
        elif spec.format == "uk_postcode":
            compact = before.str.upper().str.replace(r"\s+", "", regex=True)
            candidate = compact.str[:-3] + " " + compact.str[-3:]
            # only rewrite when the normalised value is a valid postcode; never "fix" invalid values into other values
            after = candidate.where(candidate.str.fullmatch(FORMATS["uk_postcode"], na=False), before)
            log(before != after, name, before, after, "normalise postcode")
            clean[name] = after

    dup = clean.duplicated(keep="first")
    if dup.any():
        changes.append(
            pd.DataFrame(
                {
                    "source_row": dup[dup].index.to_numpy() + row_offset,
                    "column": "*",
                    "old_value": "(row)",
                    "new_value": "(removed)",
                    "fix": "remove exact duplicate row",
                }
            )
        )
    clean = clean.loc[~dup]
    change_log = pd.concat(changes, ignore_index=True) if changes else pd.DataFrame(columns=["source_row", "column", "old_value", "new_value", "fix"])
    return clean, change_log.sort_values(["source_row", "column"], kind="stable").reset_index(drop=True)
