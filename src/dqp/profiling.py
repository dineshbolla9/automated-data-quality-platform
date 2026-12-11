"""Automatic data profiling and schema inference.

Works on text-typed frames (as loaded by `dqp.io`) and infers each column's
semantic type from its values, then computes completeness, uniqueness,
distribution and pattern statistics. `suggest_ruleset` turns a profile into a
starter YAML ruleset for a human to review.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import yaml

from dqp.engine import BOOL_TEXT, FORMATS

DEFAULT_NULLS = {"", "null", "NULL", "None", "NaN", "nan", "N/A", "n/a"}
SAMPLE_FOR_INFERENCE = 50_000


def _infer_type(values: pd.Series) -> tuple[str, float]:
    """Return (inferred_type, share of non-null values that conform)."""
    if values.empty:
        return "empty", 1.0
    sample = values.sample(min(len(values), SAMPLE_FOR_INFERENCE), random_state=0) if len(values) > SAMPLE_FOR_INFERENCE else values
    checks = [
        ("boolean", sample.str.lower().isin(BOOL_TEXT.keys()) & (sample.str.len() <= 5)),
        ("integer", sample.str.fullmatch(r"[+-]?\d+")),
        ("float", pd.to_numeric(sample, errors="coerce").notna()),
        ("date", pd.to_datetime(sample, format="%Y-%m-%d", errors="coerce").notna()),
        ("datetime", pd.to_datetime(sample, format="ISO8601", errors="coerce").notna()),
        ("email", sample.str.fullmatch(FORMATS["email"])),
    ]
    best = ("string", 1.0)
    for name, mask in checks:
        share = float(mask.mean())
        if share >= 0.95:
            # integers that are all 0/1 are better described as integer than boolean
            if name == "boolean" and sample.str.fullmatch(r"[01]").all():
                continue
            return name, share
        if share > 0.5 and best[0] == "string":
            best = (f"mostly {name}", share)
    return best


def _pattern(value: str) -> str:
    """Shape of a value: letters -> A, digits -> 9, others kept (e.g. 'GU2 7XH' -> 'AA9 9AA')."""
    return re.sub(r"\d", "9", re.sub(r"[A-Za-z]", "A", value))[:30]


def profile_column(name: str, raw: pd.Series, nulls: set[str] = DEFAULT_NULLS) -> dict:
    text = raw.astype(str)
    stripped = text.str.strip()
    is_null = stripped.isin(nulls)
    values = stripped[~is_null]
    n, nn = len(raw), int((~is_null).sum())
    inferred, conformity = _infer_type(values)
    distinct = int(values.nunique())
    top = values.value_counts().head(5)
    prof: dict = {
        "column": name,
        "inferred_type": inferred,
        "type_conformity": round(conformity, 4),
        "rows": n,
        "non_null": nn,
        "null_count": n - nn,
        "null_pct": round((n - nn) / n, 4) if n else 0.0,
        "distinct": distinct,
        "unique_pct": round(distinct / nn, 4) if nn else 0.0,
        "duplicate_values": nn - distinct,
        "top_values": "; ".join(f"{k} ({v})" for k, v in top.items()),
        "categories": sorted(values.unique().tolist()) if 0 < distinct <= 20 else None,
        "leading_trailing_space": int((text != stripped).sum()),
        "min_length": int(values.str.len().min()) if nn else None,
        "max_length": int(values.str.len().max()) if nn else None,
        "top_patterns": "; ".join(f"{k} ({v})" for k, v in values.head(SAMPLE_FOR_INFERENCE).map(_pattern).value_counts().head(3).items()),
    }
    if inferred in {"integer", "float", "mostly integer", "mostly float"}:
        num = pd.to_numeric(values, errors="coerce").dropna()
        if len(num):
            q1, q3 = num.quantile([0.25, 0.75])
            iqr = q3 - q1
            prof.update(
                {
                    "min": float(num.min()),
                    "max": float(num.max()),
                    "mean": round(float(num.mean()), 4),
                    "std": round(float(num.std()), 4) if len(num) > 1 else 0.0,
                    "median": float(num.median()),
                    "p05": float(num.quantile(0.05)),
                    "p95": float(num.quantile(0.95)),
                    "outliers_iqr": int(((num < q1 - 1.5 * iqr) | (num > q3 + 1.5 * iqr)).sum()),
                    "negative_count": int((num < 0).sum()),
                }
            )
    if inferred in {"date", "datetime", "mostly date", "mostly datetime"}:
        dt = pd.to_datetime(values, format="ISO8601", errors="coerce").dropna()
        if len(dt):
            prof.update({"min": str(dt.min()), "max": str(dt.max())})
    return prof


def profile_dataframe(df: pd.DataFrame, nulls: set[str] = DEFAULT_NULLS) -> tuple[dict, pd.DataFrame]:
    columns = pd.DataFrame([profile_column(c, df[c], nulls) for c in df.columns])
    overview = {
        "rows": len(df),
        "columns": df.shape[1],
        "exact_duplicate_rows": int(df.duplicated().sum()),
        "cells_missing_pct": round(float(columns["null_count"].sum() / max(df.size, 1)), 4) if len(columns) else 0.0,
        "memory_mb": round(float(df.memory_usage(deep=True).sum()) / 1e6, 2),
        "candidate_keys": columns.loc[(columns["unique_pct"] == 1) & (columns["null_count"] == 0), "column"].tolist() if len(columns) else [],
    }
    return overview, columns


def suggest_ruleset(dataset: str, overview: dict, columns: pd.DataFrame, max_categories: int = 20) -> str:
    """Draft a ruleset from a profile. The output is a starting point for review, not a final contract."""
    spec: dict = {"dataset": dataset, "description": "Generated by `dqp suggest` - review before use.", "columns": {}}
    if overview["candidate_keys"]:
        spec["primary_key"] = [overview["candidate_keys"][0]]
    for row in columns.itertuples():
        col: dict = {}
        base = str(row.inferred_type).replace("mostly ", "")
        if base in {"integer", "float", "boolean", "date", "datetime"}:
            col["type"] = base
        if base == "email":
            col["format"] = "email"
        if row.null_pct == 0:
            col["required"] = True
        if base == "string" and row.categories and len(row.categories) <= max_categories and row.unique_pct < 0.5:
            col["allowed_values"] = list(row.categories)
        if base in {"integer", "float"} and not np.isnan(getattr(row, "min", np.nan)):
            col["min"] = float(row.min)
            col["max"] = float(row.max)
        spec["columns"][row.column] = col
    return yaml.safe_dump(spec, sort_keys=False, allow_unicode=True)
