"""Ruleset configuration: YAML files validated into typed Pydantic models.

A ruleset describes one dataset: its columns (type, required, unique, allowed
values, formats, ranges) and table-level rules (composite keys, cross-column
comparisons, conditional requirements, referential integrity, row counts).
Every rule has a severity and a suggested corrective action; defaults are
provided per rule type and can be overridden in the YAML.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

import regex
import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_PATTERN_LENGTH = 500


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


SEVERITY_WEIGHT = {Severity.CRITICAL: 4, Severity.HIGH: 3, Severity.MEDIUM: 2, Severity.LOW: 1}

ColumnType = Literal["string", "integer", "float", "boolean", "date", "datetime"]
NamedFormat = Literal["email", "uk_postcode", "phone", "url", "uuid", "iban"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ColumnSpec(_Strict):
    type: ColumnType = "string"
    required: bool = False
    unique: bool = False
    allowed_values: list[Any] | None = None
    case_sensitive: bool = True
    format: NamedFormat | None = None
    pattern: str | None = None
    min: float | None = None
    max: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    date_format: str | None = None  # strftime format; None = ISO 8601
    min_date: str | None = None
    max_date: str | None = None
    not_in_future: bool = False
    severity: Severity | None = None  # overrides the default for every check on this column
    description: str | None = None

    @field_validator("pattern")
    @classmethod
    def _pattern_is_usable(cls, value: str | None) -> str | None:
        """Rulesets can come from untrusted users, so reject patterns that are invalid or unreasonably long.

        Catastrophic backtracking cannot be detected reliably by inspecting a pattern; it is bounded at run time
        instead (see `dqp.engine.PATTERN_VALUE_TIMEOUT_SECONDS`).
        """
        if value is None:
            return value
        if len(value) > MAX_PATTERN_LENGTH:
            raise ValueError(f"pattern is {len(value)} characters; the limit is {MAX_PATTERN_LENGTH}")
        try:
            regex.compile(value)
        except regex.error as exc:
            raise ValueError(f"pattern is not a valid regular expression: {exc}") from exc
        return value


class UniqueKeyRule(_Strict):
    type: Literal["unique_key"]
    columns: list[str]
    id: str | None = None
    severity: Severity = Severity.CRITICAL
    action: str | None = None


class CompareRule(_Strict):
    type: Literal["compare"]
    left: str
    operator: Literal["<", "<=", ">", ">=", "==", "!="]
    right: str  # column name, or a literal when right_is_value is true
    right_is_value: bool = False
    id: str | None = None
    severity: Severity = Severity.HIGH
    action: str | None = None
    description: str | None = None


class ConditionalRequiredRule(_Strict):
    type: Literal["conditional_required"]
    when_column: str
    when_values: list[Any]
    then_required: list[str]
    id: str | None = None
    severity: Severity = Severity.HIGH
    action: str | None = None


class ForeignKeyRule(_Strict):
    type: Literal["foreign_key"]
    column: str
    reference_dataset: str  # name of another dataset in the batch manifest / reference map
    reference_column: str
    id: str | None = None
    severity: Severity = Severity.CRITICAL
    action: str | None = None


class RowCountRule(_Strict):
    type: Literal["row_count"]
    min: int | None = None
    max: int | None = None
    id: str | None = None
    severity: Severity = Severity.CRITICAL
    action: str | None = None


TableRule = Annotated[
    UniqueKeyRule | CompareRule | ConditionalRequiredRule | ForeignKeyRule | RowCountRule,
    Field(discriminator="type"),
]


class RuleSet(_Strict):
    dataset: str
    description: str | None = None
    primary_key: list[str] = Field(default_factory=list)
    columns: dict[str, ColumnSpec] = Field(default_factory=dict)
    rules: list[TableRule] = Field(default_factory=list)
    allow_extra_columns: bool = True
    # Text values treated as missing (after trimming whitespace).
    null_values: list[str] = Field(default_factory=lambda: ["", "null", "NULL", "None", "NaN", "nan", "N/A", "n/a"])
    # Overall score below this threshold marks the run as FAILED (0-100).
    pass_threshold: float = 95.0

    @field_validator("pass_threshold")
    @classmethod
    def _threshold_range(cls, v: float) -> float:
        if not 0 <= v <= 100:
            raise ValueError("pass_threshold must be between 0 and 100")
        return v

    @model_validator(mode="after")
    def _check_references(self) -> RuleSet:
        known = set(self.columns)
        if not known:
            return self
        missing: list[str] = []
        for col in self.primary_key:
            if col not in known:
                missing.append(col)
        for rule in self.rules:
            cols: list[str] = []
            if isinstance(rule, UniqueKeyRule):
                cols = rule.columns
            elif isinstance(rule, CompareRule):
                cols = [rule.left] + ([] if rule.right_is_value else [rule.right])
            elif isinstance(rule, ConditionalRequiredRule):
                cols = [rule.when_column, *rule.then_required]
            elif isinstance(rule, ForeignKeyRule):
                cols = [rule.column]
            missing += [c for c in cols if c not in known]
        if missing:
            raise ValueError(f"rules reference columns not declared in 'columns': {sorted(set(missing))}")
        return self


def load_ruleset(path: str | Path) -> RuleSet:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: ruleset must be a YAML mapping")
    return RuleSet.model_validate(data)


def ruleset_from_text(text: str) -> RuleSet:
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("ruleset must be a YAML mapping")
    return RuleSet.model_validate(data)


class ManifestEntry(_Strict):
    name: str
    path: str
    ruleset: str


class Manifest(_Strict):
    """A batch of related datasets validated together (enables foreign-key checks)."""

    datasets: list[ManifestEntry]

    @classmethod
    def load(cls, path: str | Path) -> Manifest:
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
