"""Validation engine.

Runs every configured check against a text-typed DataFrame and returns:

* `issues`  – one row per failing (row, check) with source row reference,
  column, offending value, category, severity and a suggested action;
* `rule_results` – one row per check with evaluated / failed counts, which
  drive the quality score.

All checks are vectorised (no Python loop over rows). Type conformance is
checked with Pandera's lazy coercion so that every failing value is reported.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pandera.pandas as pa
from pandera.engines import pandas_engine

from dqp.config import (
    SEVERITY_WEIGHT,
    ColumnSpec,
    CompareRule,
    ConditionalRequiredRule,
    ForeignKeyRule,
    RowCountRule,
    RuleSet,
    Severity,
    UniqueKeyRule,
)

log = logging.getLogger(__name__)

# Report categories (one Excel sheet each) and quality dimensions (score breakdown)
MISSING, DUPLICATE, FORMAT, SCHEMA = "Missing values", "Duplicate records", "Invalid format", "Schema violation"
BUSINESS, REFERENTIAL, CATEGORY, RANGE = "Business rule", "Referential integrity", "Unexpected category", "Out of range"
DIMENSION = {
    MISSING: "completeness",
    DUPLICATE: "uniqueness",
    FORMAT: "validity",
    SCHEMA: "validity",
    CATEGORY: "validity",
    RANGE: "validity",
    BUSINESS: "consistency",
    REFERENTIAL: "integrity",
}

FORMATS = {
    "email": r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$",
    "uk_postcode": r"^(GIR ?0AA|[A-Z]{1,2}[0-9][A-Z0-9]? ?[0-9][A-Z]{2})$",
    "phone": r"^\+?[0-9][0-9 ()-]{6,18}[0-9]$",
    "url": r"^https?://[^\s/$.?#].[^\s]*$",
    "uuid": r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
    # Structure only (ISO 13616): country code, check digits, 11-30 alphanumerics.
    # The mod-97 checksum is applied on top in _iban_valid.
    "iban": r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$",
}


def _iban_valid(value: str) -> bool:
    """ISO 13616 IBAN check: structure plus the ISO 7064 mod-97-10 checksum.

    ``value`` must already be upper-cased with spaces removed. Per-country
    lengths are not enforced; the checksum catches single-character errors
    and almost all transpositions.
    """
    if not re.fullmatch(FORMATS["iban"], value):
        return False
    rearranged = value[4:] + value[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


BOOL_TEXT = {"true": True, "false": False, "yes": True, "no": False, "y": True, "n": False, "1": True, "0": False, "t": True, "f": False}

ISSUE_COLUMNS = ["source_row", "column", "value", "rule_id", "rule_type", "category", "dimension", "severity", "message", "suggested_action"]
RESULT_COLUMNS = ["rule_id", "rule_type", "category", "dimension", "columns", "severity", "evaluated", "failed", "pass_rate", "description"]


@dataclass
class ValidationResult:
    dataset: str
    rows: int
    columns: int
    issues: pd.DataFrame
    rule_results: pd.DataFrame
    score: float
    dimension_scores: dict[str, float]
    clean_row_rate: float
    passed: bool
    pass_threshold: float
    seconds: float
    row_reference: str = "spreadsheet row (header = row 1)"
    meta: dict = field(default_factory=dict)

    def summary(self) -> dict:
        sev = self.issues["severity"].value_counts().to_dict() if len(self.issues) else {}
        cat = self.issues["category"].value_counts().to_dict() if len(self.issues) else {}
        return {
            "dataset": self.dataset,
            "rows": self.rows,
            "columns": self.columns,
            "score": round(self.score, 2),
            "passed": self.passed,
            "pass_threshold": self.pass_threshold,
            "clean_row_rate": round(self.clean_row_rate, 4),
            "dimension_scores": {k: round(v, 2) for k, v in self.dimension_scores.items()},
            "issues_total": len(self.issues),
            "issues_by_severity": {s.value: int(sev.get(s.value, 0)) for s in Severity},
            "issues_by_category": {k: int(v) for k, v in cat.items()},
            "rules_evaluated": len(self.rule_results),
            "rules_failed": int((self.rule_results["failed"] > 0).sum()) if len(self.rule_results) else 0,
            "seconds": round(self.seconds, 3),
            **self.meta,
        }


class _Collector:
    """Accumulates issue chunks and per-rule results."""

    def __init__(self, row_offset: int) -> None:
        self.row_offset = row_offset
        self.chunks: list[pd.DataFrame] = []
        self.results: list[dict] = []

    def add(
        self,
        *,
        rule_id: str,
        rule_type: str,
        category: str,
        severity: Severity,
        columns: list[str],
        evaluated: int,
        failing_index: pd.Index | np.ndarray,
        column: str,
        values: pd.Series | None,
        message: str | pd.Series,
        action: str | pd.Series,
        description: str = "",
    ) -> None:
        failing_index = pd.Index(failing_index)
        failed = len(failing_index.unique())
        self.results.append(
            {
                "rule_id": rule_id,
                "rule_type": rule_type,
                "category": category,
                "dimension": DIMENSION[category],
                "columns": ", ".join(columns),
                "severity": severity.value,
                "evaluated": int(evaluated),
                "failed": int(failed),
                "pass_rate": 1.0 if evaluated == 0 else 1 - failed / evaluated,
                "description": description,
            }
        )
        if failed == 0:
            return
        n = len(failing_index)
        chunk = pd.DataFrame(
            {
                "source_row": (failing_index.to_numpy() + self.row_offset) if n else np.array([], dtype=int),
                "column": column,
                "value": values.reindex(failing_index).to_numpy() if values is not None else "",
                "rule_id": rule_id,
                "rule_type": rule_type,
                "category": category,
                "dimension": DIMENSION[category],
                "severity": severity.value,
                "message": message.reindex(failing_index).to_numpy() if isinstance(message, pd.Series) else message,
                "suggested_action": action.reindex(failing_index).to_numpy() if isinstance(action, pd.Series) else action,
            }
        )
        self.chunks.append(chunk)

    def frames(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        issues = pd.concat(self.chunks, ignore_index=True) if self.chunks else pd.DataFrame(columns=ISSUE_COLUMNS)
        if len(issues):
            issues = issues.sort_values(["source_row", "column", "rule_id"], kind="stable").reset_index(drop=True)
        return issues[ISSUE_COLUMNS], pd.DataFrame(self.results, columns=RESULT_COLUMNS)


# --------------------------------------------------------------------------- helpers


def _sev(spec: ColumnSpec, default: Severity) -> Severity:
    return spec.severity or default


def _parse_dates(values: pd.Series, fmt: str | None, with_time: bool) -> pd.Series:
    if fmt:
        return pd.to_datetime(values, format=fmt, errors="coerce")
    return pd.to_datetime(values, format="ISO8601" if with_time else "%Y-%m-%d", errors="coerce")


def _bound(value: str) -> pd.Timestamp:
    return pd.Timestamp(date.today()) if value == "today" else pd.Timestamp(value)


def _pandera_dtype(spec: ColumnSpec):
    if spec.type == "integer":
        return "Int64"
    if spec.type == "float":
        return "Float64"
    if spec.type == "boolean":
        return "boolean"
    fmt = spec.date_format or ("%Y-%m-%d" if spec.type == "date" else "ISO8601")
    return pandas_engine.DateTime(to_datetime_kwargs={"format": fmt})


# --------------------------------------------------------------------------- column checks


def _type_checks(df: pd.DataFrame, present: pd.DataFrame, rs: RuleSet, c: _Collector) -> dict[str, pd.Series]:
    """Pandera lazy coercion over all typed columns; returns parsed typed series for range checks."""
    typed_cols = {n: s for n, s in rs.columns.items() if s.type != "string" and n in df.columns}
    parsed: dict[str, pd.Series] = {}
    if not typed_cols:
        return parsed

    candidate = pd.DataFrame(index=df.index)
    for name, spec in typed_cols.items():
        col = df[name].str.strip().where(present[name], None)
        if spec.type == "boolean":
            col = col.map(lambda v: BOOL_TEXT.get(v.lower(), v) if isinstance(v, str) else v)
        candidate[name] = col.astype(object)

    schema = pa.DataFrameSchema({n: pa.Column(_pandera_dtype(s), nullable=True, coerce=True) for n, s in typed_cols.items()}, strict=False)
    failures: pd.DataFrame
    try:
        schema.validate(candidate, lazy=True)
        failures = pd.DataFrame(columns=["column", "index"])
    except pa.errors.SchemaErrors as exc:
        fc = exc.failure_cases
        failures = fc[fc["check"].astype(str).str.startswith("coerce_dtype") & fc["index"].notna()]

    for name, spec in typed_cols.items():
        failing = pd.Index(failures.loc[failures["column"] == name, "index"].astype(int).unique())
        expected = spec.type + (f" ({spec.date_format})" if spec.date_format else "")
        c.add(
            rule_id=f"{name}.type",
            rule_type="type",
            category=SCHEMA,
            severity=_sev(spec, Severity.HIGH),
            columns=[name],
            evaluated=int(present[name].sum()),
            failing_index=failing,
            column=name,
            values=df[name],
            message=f"value cannot be read as {expected}",
            action=f"Correct the value at source or fix the extract so '{name}' is delivered as {expected}.",
            description=f"'{name}' conforms to type {expected}",
        )
        ok = present[name] & ~df.index.isin(failing)
        col = candidate[name].where(ok, None)
        if spec.type in {"integer", "float"}:
            parsed[name] = pd.to_numeric(col, errors="coerce")
        elif spec.type in {"date", "datetime"}:
            parsed[name] = _parse_dates(col, spec.date_format, spec.type == "datetime")
        else:
            parsed[name] = col
    return parsed


def _column_checks(
    df: pd.DataFrame,
    present: pd.DataFrame,
    rs: RuleSet,
    parsed: dict[str, pd.Series],
    c: _Collector,
    unique_state: dict[str, dict[str, int]] | None = None,
) -> None:
    pk = set(rs.primary_key)
    for name, spec in rs.columns.items():
        if name not in df.columns:
            continue
        raw = df[name]
        has = present[name]
        stripped = raw.str.strip()

        if spec.required or name in pk:
            c.add(
                rule_id=f"{name}.required",
                rule_type="required",
                category=MISSING,
                severity=_sev(spec, Severity.CRITICAL if name in pk else Severity.HIGH),
                columns=[name],
                evaluated=len(df),
                failing_index=df.index[~has],
                column=name,
                values=raw,
                message="required value is missing",
                action=f"Populate '{name}' at source; if genuinely unknown, agree a default with the data owner.",
                description=f"'{name}' is populated",
            )

        if spec.unique or (name in pk and len(rs.primary_key) == 1):
            key = stripped.where(has)
            if unique_state is not None:
                # Chunked mode: `state` maps value -> first global row index seen in earlier chunks.
                state = unique_state.setdefault(name, {})
                intra_first = df.index.to_series().groupby(key).transform("min")
                prior = key.map(state)
                dup = has & (prior.notna() | key.duplicated(keep="first"))
                first_global = prior.fillna(intra_first)
                is_first_in_chunk = has & (df.index.to_series() == intra_first)
                for value, idx in zip(key[is_first_in_chunk], df.index[is_first_in_chunk], strict=True):
                    state.setdefault(str(value), int(idx))
            else:
                dup = key.duplicated(keep="first") & has
                first_global = df.index.to_series().groupby(key).transform("min")
            first_row = (first_global + c.row_offset).astype("Int64")
            c.add(
                rule_id=f"{name}.unique",
                rule_type="unique",
                category=DUPLICATE,
                severity=_sev(spec, Severity.CRITICAL if name in pk else Severity.HIGH),
                columns=[name],
                evaluated=int(has.sum()),
                failing_index=df.index[dup],
                column=name,
                values=raw,
                message="duplicate value; first occurrence at row " + first_row.astype(str),
                action="Investigate the duplicate key: merge or remove the duplicate record, or re-key it.",
                description=f"'{name}' is unique",
            )

        if spec.allowed_values is not None:
            allowed = [str(v) for v in spec.allowed_values]
            ok = raw.isin(allowed) if spec.case_sensitive else stripped.str.lower().isin([a.lower() for a in allowed])
            bad = has & ~ok
            canonical = {a.lower(): a for a in allowed}
            near = stripped.str.lower().map(canonical)
            generic = f"Map to one of the allowed values {allowed[:8]}{'...' if len(allowed) > 8 else ''} or extend the reference list."
            action = near.map(lambda v, g=generic: f"Standardise to '{v}' (case/whitespace variant)." if isinstance(v, str) else g)
            c.add(
                rule_id=f"{name}.allowed_values",
                rule_type="allowed_values",
                category=CATEGORY,
                severity=_sev(spec, Severity.MEDIUM),
                columns=[name],
                evaluated=int(has.sum()),
                failing_index=df.index[bad],
                column=name,
                values=raw,
                message="unexpected category value",
                action=action,
                description=f"'{name}' in allowed set ({len(allowed)} values)",
            )

        if spec.format or spec.pattern:
            pattern = FORMATS[spec.format] if spec.format else spec.pattern
            label = spec.format or f"pattern {spec.pattern}"
            if spec.format == "iban":
                # IBANs are commonly printed in groups of four; compare them compact and upper-case.
                text = stripped.str.replace(" ", "", regex=False).str.upper()
                bad = has & ~text.map(lambda v: isinstance(v, str) and _iban_valid(v)).astype(bool)
            else:
                text = stripped if spec.format != "uk_postcode" else stripped.str.upper()
                bad = has & ~text.str.fullmatch(pattern, flags=0 if spec.format != "email" else re.IGNORECASE, na=False)
            c.add(
                rule_id=f"{name}.format",
                rule_type="format",
                category=FORMAT,
                severity=_sev(spec, Severity.MEDIUM),
                columns=[name],
                evaluated=int(has.sum()),
                failing_index=df.index[bad],
                column=name,
                values=raw,
                message=f"does not match expected format: {label}",
                action=f"Correct the {label} value at source; add input validation on the capturing system.",
                description=f"'{name}' matches {label}",
            )

        if spec.min_length is not None or spec.max_length is not None:
            length = stripped.str.len()
            bad = has & ((length < (spec.min_length or 0)) | (length > (spec.max_length or 10**9)))
            c.add(
                rule_id=f"{name}.length",
                rule_type="length",
                category=FORMAT,
                severity=_sev(spec, Severity.LOW),
                columns=[name],
                evaluated=int(has.sum()),
                failing_index=df.index[bad],
                column=name,
                values=raw,
                message=f"length outside [{spec.min_length}, {spec.max_length}]",
                action="Check for truncation or padding in the extract.",
                description=f"'{name}' length within bounds",
            )

        if name in parsed and (spec.min is not None or spec.max is not None) and spec.type in {"integer", "float"}:
            v = parsed[name]
            bad = v.notna() & ((v < spec.min if spec.min is not None else False) | (v > spec.max if spec.max is not None else False))
            c.add(
                rule_id=f"{name}.range",
                rule_type="range",
                category=RANGE,
                severity=_sev(spec, Severity.MEDIUM),
                columns=[name],
                evaluated=int(v.notna().sum()),
                failing_index=df.index[bad],
                column=name,
                values=raw,
                message=f"outside allowed range [{spec.min}, {spec.max}]",
                action="Verify the value with the source system; correct sign/unit errors.",
                description=f"'{name}' within [{spec.min}, {spec.max}]",
            )

        if name in parsed and spec.type in {"date", "datetime"} and (spec.min_date or spec.max_date or spec.not_in_future):
            v = parsed[name]
            bad = pd.Series(False, index=df.index)
            if spec.min_date:
                bad |= v < _bound(spec.min_date)
            if spec.max_date:
                bad |= v > _bound(spec.max_date)
            if spec.not_in_future:
                bad |= v > pd.Timestamp(datetime.now(UTC).replace(tzinfo=None))
            bad &= v.notna()
            c.add(
                rule_id=f"{name}.date_range",
                rule_type="date_range",
                category=RANGE,
                severity=_sev(spec, Severity.HIGH),
                columns=[name],
                evaluated=int(v.notna().sum()),
                failing_index=df.index[bad],
                column=name,
                values=raw,
                message="date outside allowed window" + (" (future date)" if spec.not_in_future else ""),
                action="Check for keying errors (day/month swap, wrong year) and correct at source.",
                description=f"'{name}' within date window",
            )


# --------------------------------------------------------------------------- table checks


def _typed_for_compare(df: pd.DataFrame, rs: RuleSet, parsed: dict[str, pd.Series], col: str) -> pd.Series:
    if col in parsed:
        return parsed[col]
    return df[col].str.strip().replace("", None)


def _rules_with_ids(rs: RuleSet) -> list[tuple]:
    """Table rules (with the composite primary key first) paired with their result rule_id."""
    rules = list(rs.rules)
    if len(rs.primary_key) > 1:
        rules.insert(0, UniqueKeyRule(type="unique_key", columns=rs.primary_key, id="primary_key"))
    return [(rule, rule.id or f"rule_{i}_{rule.type}") for i, rule in enumerate(rules, 1)]


def _table_checks(
    df: pd.DataFrame,
    present: pd.DataFrame,
    rs: RuleSet,
    parsed: dict[str, pd.Series],
    refs: dict[str, pd.DataFrame],
    c: _Collector,
    unique_key_state: dict[str, dict[tuple, int]] | None = None,
    fk_keys: Mapping[tuple[str, str], set[str]] | None = None,
    chunked: bool = False,
) -> None:
    for rule, rid in _rules_with_ids(rs):
        if isinstance(rule, RowCountRule):
            if chunked:
                # Placeholder keeps the rule's position; validate_chunked fills in totals at the end.
                c.results.append(
                    {
                        "rule_id": rid,
                        "rule_type": "row_count",
                        "category": SCHEMA,
                        "dimension": DIMENSION[SCHEMA],
                        "columns": "",
                        "severity": rule.severity.value,
                        "evaluated": 0,
                        "failed": 0,
                        "pass_rate": 1.0,
                        "description": "",
                    }
                )
                continue
            n = len(df)
            bad = (rule.min is not None and n < rule.min) or (rule.max is not None and n > rule.max)
            c.results.append(
                {
                    "rule_id": rid,
                    "rule_type": "row_count",
                    "category": SCHEMA,
                    "dimension": DIMENSION[SCHEMA],
                    "columns": "",
                    "severity": rule.severity.value,
                    "evaluated": 1,
                    "failed": int(bad),
                    "pass_rate": 0.0 if bad else 1.0,
                    "description": f"row count {n} within [{rule.min}, {rule.max}]",
                }
            )
            continue

        cols_needed = {
            UniqueKeyRule: lambda r: r.columns,
            CompareRule: lambda r: [r.left] + ([] if r.right_is_value else [r.right]),
            ConditionalRequiredRule: lambda r: [r.when_column, *r.then_required],
            ForeignKeyRule: lambda r: [r.column],
        }[type(rule)](rule)
        if any(col not in df.columns for col in cols_needed):
            continue  # missing columns are reported as schema violations

        if isinstance(rule, UniqueKeyRule):
            complete = present[rule.columns].all(axis=1)
            key = df[rule.columns].apply(lambda s: s.str.strip())
            if unique_key_state is not None:
                # Chunked mode: walk the chunk in order, keeping first-seen row per key across chunks.
                state = unique_key_state.setdefault(rid, {})
                dup_flags = []
                for idx, tup, is_complete in zip(df.index, key.itertuples(index=False, name=None), complete, strict=True):
                    if is_complete and tup in state:
                        dup_flags.append(True)
                    else:
                        dup_flags.append(False)
                        if is_complete:
                            state[tup] = int(idx)
                dup = pd.Series(dup_flags, index=df.index)
            else:
                dup = key.duplicated(keep="first") & complete
            c.add(
                rule_id=rid,
                rule_type="unique_key",
                category=DUPLICATE,
                severity=rule.severity,
                columns=rule.columns,
                evaluated=int(complete.sum()),
                failing_index=df.index[dup],
                column=" + ".join(rule.columns),
                values=key.astype(str).agg(" | ".join, axis=1),
                message="duplicate business key",
                action=rule.action or "Resolve the duplicate business key: keep the authoritative record and retire the others.",
                description=f"unique combination of {rule.columns}",
            )
        elif isinstance(rule, CompareRule):
            left = _typed_for_compare(df, rs, parsed, rule.left)
            if rule.right_is_value:
                right_val = rule.right
                if pd.api.types.is_numeric_dtype(left):
                    right_val = float(rule.right)
                elif pd.api.types.is_datetime64_any_dtype(left):
                    right_val = _bound(rule.right)
                right = pd.Series(right_val, index=df.index)
                label = f"{rule.left} {rule.operator} {rule.right}"
            else:
                right = _typed_for_compare(df, rs, parsed, rule.right)
                label = f"{rule.left} {rule.operator} {rule.right}"
            both = left.notna() & right.notna()
            op = {"<": np.less, "<=": np.less_equal, ">": np.greater, ">=": np.greater_equal, "==": np.equal, "!=": np.not_equal}[rule.operator]
            ok = pd.Series(False, index=df.index)
            ok[both] = op(left[both], right[both]).astype(bool)
            bad = both & ~ok
            shown = df[rule.left].astype(str) + (" vs " + df[rule.right].astype(str) if not rule.right_is_value else "")
            c.add(
                rule_id=rid,
                rule_type="compare",
                category=BUSINESS,
                severity=rule.severity,
                columns=cols_needed,
                evaluated=int(both.sum()),
                failing_index=df.index[bad],
                column=rule.left,
                values=shown,
                message=f"business rule failed: {rule.description or label}",
                action=rule.action or f"Review the record: '{label}' must hold.",
                description=rule.description or label,
            )
        elif isinstance(rule, ConditionalRequiredRule):
            trigger = df[rule.when_column].str.strip().isin([str(v) for v in rule.when_values])
            for col in rule.then_required:
                bad = trigger & ~present[col]
                c.add(
                    rule_id=f"{rid}.{col}",
                    rule_type="conditional_required",
                    category=BUSINESS,
                    severity=rule.severity,
                    columns=[rule.when_column, col],
                    evaluated=int(trigger.sum()),
                    failing_index=df.index[bad],
                    column=col,
                    values=df[rule.when_column],
                    message=f"'{col}' is required when {rule.when_column} in {rule.when_values}",
                    action=rule.action or f"Populate '{col}' for these records before they progress.",
                    description=f"{col} required when {rule.when_column} in {rule.when_values}",
                )
        elif isinstance(rule, ForeignKeyRule):
            if fk_keys is not None:
                keys = fk_keys.get((rule.reference_dataset, rule.reference_column))
            else:
                ref = refs.get(rule.reference_dataset)
                keys = set(ref[rule.reference_column].astype(str).str.strip()) if ref is not None and rule.reference_column in ref.columns else None
            if keys is None:
                log.warning("reference dataset missing; foreign key skipped", extra={"rule": rid, "reference": rule.reference_dataset})
                c.results.append(
                    {
                        "rule_id": rid,
                        "rule_type": "foreign_key",
                        "category": REFERENTIAL,
                        "dimension": "integrity",
                        "columns": rule.column,
                        "severity": rule.severity.value,
                        "evaluated": 0,
                        "failed": 0,
                        "pass_rate": 1.0,
                        "description": f"SKIPPED: reference '{rule.reference_dataset}' not supplied",
                    }
                )
                continue
            has = present[rule.column]
            bad = has & ~df[rule.column].str.strip().isin(keys)
            c.add(
                rule_id=rid,
                rule_type="foreign_key",
                category=REFERENTIAL,
                severity=rule.severity,
                columns=[rule.column],
                evaluated=int(has.sum()),
                failing_index=df.index[bad],
                column=rule.column,
                values=df[rule.column],
                message=f"no matching {rule.reference_dataset}.{rule.reference_column}",
                action=rule.action or f"Create the missing {rule.reference_dataset} record or correct the reference.",
                description=f"{rule.column} references {rule.reference_dataset}.{rule.reference_column}",
            )


# --------------------------------------------------------------------------- entry point


def _schema_checks(columns, rs: RuleSet, c: _Collector, row_offset: int) -> None:
    """Declared columns present / unexpected columns. Runs once, on the header."""
    for name in rs.columns:
        if name not in columns:
            c.results.append(
                {
                    "rule_id": f"{name}.present",
                    "rule_type": "column_present",
                    "category": SCHEMA,
                    "dimension": "validity",
                    "columns": name,
                    "severity": Severity.CRITICAL.value,
                    "evaluated": 1,
                    "failed": 1,
                    "pass_rate": 0.0,
                    "description": f"column '{name}' missing from dataset",
                }
            )
            c.chunks.append(
                pd.DataFrame(
                    [
                        {
                            "source_row": 1 if row_offset == 2 else 0,
                            "column": name,
                            "value": "",
                            "rule_id": f"{name}.present",
                            "rule_type": "column_present",
                            "category": SCHEMA,
                            "dimension": "validity",
                            "severity": "critical",
                            "message": "declared column is missing from the dataset",
                            "suggested_action": "Fix the extract or update the ruleset if the column was renamed.",
                        }
                    ]
                )
            )
    if not rs.allow_extra_columns:
        for extra in [col for col in columns if col not in rs.columns]:
            c.results.append(
                {
                    "rule_id": f"{extra}.unexpected",
                    "rule_type": "unexpected_column",
                    "category": SCHEMA,
                    "dimension": "validity",
                    "columns": extra,
                    "severity": Severity.LOW.value,
                    "evaluated": 1,
                    "failed": 1,
                    "pass_rate": 0.0,
                    "description": f"unexpected column '{extra}'",
                }
            )


def _build_result(
    rs: RuleSet,
    *,
    rows: int,
    columns: int,
    issues: pd.DataFrame,
    results: pd.DataFrame,
    row_offset: int,
    row_reference: str,
    seconds: float,
    extra_meta: dict | None = None,
) -> ValidationResult:
    """Score/pass computation shared by validate() and validate_chunked()."""
    weights = results["severity"].map({s.value: w for s, w in SEVERITY_WEIGHT.items()}) if len(results) else pd.Series(dtype=float)
    score = 100.0 * float((weights * results["pass_rate"]).sum() / weights.sum()) if len(results) else 100.0
    dims = {}
    for dim, grp in results.groupby("dimension"):
        w = weights.loc[grp.index]
        dims[dim] = 100.0 * float((w * grp["pass_rate"]).sum() / w.sum())
    rows_with_issues = issues.loc[issues["source_row"] >= row_offset, "source_row"].nunique() if len(issues) else 0
    clean_rate = 1 - rows_with_issues / rows if rows else 1.0
    critical_failed = bool(((results["severity"] == "critical") & (results["failed"] > 0)).any()) if len(results) else False
    passed = score >= rs.pass_threshold and not critical_failed
    log.info(
        "validation complete",
        extra={"dataset": rs.dataset, "rows": rows, "score": round(score, 2), "issues": len(issues), "seconds": round(seconds, 3)},
    )
    return ValidationResult(
        dataset=rs.dataset,
        rows=rows,
        columns=columns,
        issues=issues,
        rule_results=results,
        score=score,
        dimension_scores=dims,
        clean_row_rate=clean_rate,
        passed=passed,
        pass_threshold=rs.pass_threshold,
        seconds=seconds,
        row_reference=row_reference,
        meta={"critical_rule_failed": critical_failed, **(extra_meta or {})},
    )


def validate(
    df: pd.DataFrame,
    rs: RuleSet,
    references: dict[str, pd.DataFrame] | None = None,
    row_offset: int = 2,
    row_reference: str = "spreadsheet row (header = row 1)",
) -> ValidationResult:
    """Validate a text-typed DataFrame against a ruleset."""
    start = time.perf_counter()
    c = _Collector(row_offset)
    df = df.reset_index(drop=True)
    nulls = set(rs.null_values)
    present = df.apply(lambda s: ~s.astype(str).str.strip().isin(nulls)) if len(df.columns) else pd.DataFrame(index=df.index)

    _schema_checks(df.columns, rs, c, row_offset)

    parsed = _type_checks(df, present, rs, c)
    _column_checks(df, present, rs, parsed, c)
    _table_checks(df, present, rs, parsed, references or {}, c)

    # whole-row duplicates (always checked)
    dup_rows = df.duplicated(keep="first")
    c.add(
        rule_id="dataset.duplicate_rows",
        rule_type="duplicate_row",
        category=DUPLICATE,
        severity=Severity.MEDIUM,
        columns=["*"],
        evaluated=len(df),
        failing_index=df.index[dup_rows],
        column="*",
        values=None,
        message="exact duplicate of an earlier row",
        action="Remove the duplicate row (safe automatic fix).",
        description="no exact duplicate rows",
    )

    issues, results = c.frames()
    return _build_result(
        rs,
        rows=len(df),
        columns=df.shape[1],
        issues=issues,
        results=results,
        row_offset=row_offset,
        row_reference=row_reference,
        seconds=time.perf_counter() - start,
    )


def _row_digest(tup: tuple) -> bytes:
    return hashlib.blake2b(repr(tup).encode(), digest_size=16).digest()


def validate_chunked(
    chunks: Iterable[pd.DataFrame],
    rs: RuleSet,
    references: dict[str, pd.DataFrame] | None = None,
    reference_keys: Mapping[tuple[str, str], set[str]] | None = None,
    row_offset: int = 2,
    row_reference: str = "spreadsheet row (header = row 1)",
    chunk_size: int | None = None,
) -> ValidationResult:
    """Validate a dataset chunk by chunk; results match `validate()` on the whole frame.

    Each chunk must be text-typed (as from `dqp.io.iter_dataset_chunks`) and its
    index must be the global 0-based row position. Chunks whose index restarts
    at 0 after the first chunk are re-based onto the running row count.

    Memory stays proportional to one chunk plus bounded state: seen values for
    unique / composite-key checks, a digest per distinct row for exact-duplicate
    detection, the distinct reference keys for foreign keys, and the issue rows
    themselves (the full exception list is still materialised for reporting).

    Per-row checks (required, type, format, allowed values, length, ranges,
    compare, conditional-required) are computed incrementally per chunk;
    unique, composite-key, duplicate-row and row-count checks aggregate the
    cross-chunk state. `reference_keys` maps (dataset, column) -> stripped key
    set, e.g. built by `dqp.io.collect_reference_keys`; `references` frames are
    also accepted and converted to key sets once.
    """
    start = time.perf_counter()
    fk_keys: dict[tuple[str, str], set[str]] | None = None
    if reference_keys is not None or references is not None:
        fk_keys = {tuple(k): set(v) for k, v in (reference_keys or {}).items()}
        for rule, _rid in _rules_with_ids(rs):
            if isinstance(rule, ForeignKeyRule):
                frame = (references or {}).get(rule.reference_dataset)
                key = (rule.reference_dataset, rule.reference_column)
                if frame is not None and rule.reference_column in frame.columns and key not in fk_keys:
                    fk_keys[key] = set(frame[rule.reference_column].astype(str).str.strip())
    row_count_rules = {rid: rule for rule, rid in _rules_with_ids(rs) if isinstance(rule, RowCountRule)}

    aggregated: dict[str, dict] = {}
    issue_chunks: list[pd.DataFrame] = []
    unique_state: dict[str, dict[str, int]] = {}
    unique_key_state: dict[str, dict[tuple, int]] = {}
    seen_rows: set[bytes] = set()
    nulls = set(rs.null_values)
    total = 0
    n_columns = 0
    header: list | None = None
    max_chunk = 0
    seen_any = False
    schema_done = False

    def _merge(results_df: pd.DataFrame) -> None:
        for rec in results_df.to_dict("records"):
            rid = rec["rule_id"]
            if rid in aggregated:
                aggregated[rid]["evaluated"] = int(aggregated[rid]["evaluated"]) + int(rec["evaluated"])
                aggregated[rid]["failed"] = int(aggregated[rid]["failed"]) + int(rec["failed"])
            else:
                aggregated[rid] = dict(rec)

    for chunk in chunks:
        seen_any = True
        chunk = chunk.copy()
        if header is None:
            header = list(chunk.columns)
            n_columns = len(header)
        elif set(chunk.columns) == set(header) and list(chunk.columns) != header:
            chunk = chunk[header]
        if len(chunk) and int(chunk.index[0]) == 0 and total > 0:
            chunk.index = pd.RangeIndex(total, total + len(chunk))
            log.warning("chunk index restarted at 0; re-based onto running row count", extra={"dataset": rs.dataset})
        max_chunk = max(max_chunk, len(chunk))
        c = _Collector(row_offset)
        if not schema_done:
            _schema_checks(chunk.columns, rs, c, row_offset)
            schema_done = True
        present = chunk.apply(lambda s: ~s.astype(str).str.strip().isin(nulls)) if len(chunk.columns) else pd.DataFrame(index=chunk.index)
        parsed = _type_checks(chunk, present, rs, c)
        _column_checks(chunk, present, rs, parsed, c, unique_state=unique_state)
        _table_checks(chunk, present, rs, parsed, references or {}, c, unique_key_state=unique_key_state, fk_keys=fk_keys, chunked=True)

        dup_flags = []
        for tup in chunk.itertuples(index=False, name=None):
            digest = _row_digest(tup)
            if digest in seen_rows:
                dup_flags.append(True)
            else:
                seen_rows.add(digest)
                dup_flags.append(False)
        c.add(
            rule_id="dataset.duplicate_rows",
            rule_type="duplicate_row",
            category=DUPLICATE,
            severity=Severity.MEDIUM,
            columns=["*"],
            evaluated=len(chunk),
            failing_index=chunk.index[pd.Series(dup_flags, index=chunk.index)],
            column="*",
            values=None,
            message="exact duplicate of an earlier row",
            action="Remove the duplicate row (safe automatic fix).",
            description="no exact duplicate rows",
        )
        chunk_issues, chunk_results = c.frames()
        if len(chunk_issues):
            issue_chunks.append(chunk_issues)
        _merge(chunk_results)
        total += len(chunk)

    if not seen_any:
        c = _Collector(row_offset)
        _schema_checks([], rs, c, row_offset)
        c.add(
            rule_id="dataset.duplicate_rows",
            rule_type="duplicate_row",
            category=DUPLICATE,
            severity=Severity.MEDIUM,
            columns=["*"],
            evaluated=0,
            failing_index=pd.Index([], dtype=int),
            column="*",
            values=None,
            message="exact duplicate of an earlier row",
            action="Remove the duplicate row (safe automatic fix).",
            description="no exact duplicate rows",
        )
        _merge(c.frames()[1])

    for rec in aggregated.values():
        evaluated, failed = int(rec["evaluated"]), int(rec["failed"])
        rec["evaluated"], rec["failed"] = evaluated, failed
        rec["pass_rate"] = 1.0 if evaluated == 0 else 1 - failed / evaluated
    for rid, rule in row_count_rules.items():
        bad = (rule.min is not None and total < rule.min) or (rule.max is not None and total > rule.max)
        final = {
            "rule_id": rid,
            "rule_type": "row_count",
            "category": SCHEMA,
            "dimension": DIMENSION[SCHEMA],
            "columns": "",
            "severity": rule.severity.value,
            "evaluated": 1,
            "failed": int(bad),
            "pass_rate": 0.0 if bad else 1.0,
            "description": f"row count {total} within [{rule.min}, {rule.max}]",
        }
        if rid in aggregated:
            aggregated[rid].update(final)
        else:
            aggregated[rid] = final

    results = pd.DataFrame(list(aggregated.values()), columns=RESULT_COLUMNS)
    if issue_chunks:
        issues = pd.concat(issue_chunks, ignore_index=True)
        issues = issues.sort_values(["source_row", "column", "rule_id"], kind="stable").reset_index(drop=True)[ISSUE_COLUMNS]
    else:
        issues = pd.DataFrame(columns=ISSUE_COLUMNS)
    reported_size = chunk_size if chunk_size is not None else max_chunk
    return _build_result(
        rs,
        rows=total,
        columns=n_columns,
        issues=issues,
        results=results,
        row_offset=row_offset,
        row_reference=row_reference,
        seconds=time.perf_counter() - start,
        extra_meta={"chunked": True, "chunk_size": int(reported_size)},
    )
