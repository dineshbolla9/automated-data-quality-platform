"""Validation pipeline: load → profile → validate → (clean → re-validate) → history → report.

Outputs for each run go to `<output_dir>/<dataset>/<timestamp>_<run_id>/`:
  report.xlsx, exceptions.csv, summary.json and, with `clean=True`,
  <dataset>_cleaned.csv + cleaning_log.csv. Inputs are never written to.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from dqp.config import ForeignKeyRule, Manifest, RuleSet, load_ruleset
from dqp.engine import ValidationResult, validate, validate_chunked
from dqp.history import HistoryStore, regression_check
from dqp.io import (
    CHUNKABLE,
    HEADER_OFFSET,
    LoadedDataset,
    collect_reference_keys,
    dataset_columns,
    file_sha256,
    iter_dataset_chunks,
    read_dataset,
    write_dataframe,
)
from dqp.profiling import profile_dataframe
from dqp.remediation import remediate
from dqp.report_excel import write_report

log = logging.getLogger(__name__)


@dataclass
class RunOutput:
    run_id: str
    dataset: str
    result: ValidationResult
    output_dir: Path
    report_path: Path
    summary: dict
    alerts: list[dict] = field(default_factory=list)
    cleaned_path: Path | None = None
    after: ValidationResult | None = None


def _ruleset_hash(rs: RuleSet) -> str:
    return hashlib.sha256(rs.model_dump_json().encode()).hexdigest()


def run_one(
    data: LoadedDataset,
    rs: RuleSet,
    output_dir: Path,
    history: HistoryStore | None = None,
    references: dict[str, pd.DataFrame] | None = None,
    clean: bool = False,
    ruleset_label: str = "",
) -> RunOutput:
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(UTC)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    out = output_dir / rs.dataset / f"{stamp}_{run_id}"
    out.mkdir(parents=True, exist_ok=True)
    if out.resolve() == data.path.parent.resolve():
        raise ValueError("output directory must differ from the input file's directory")

    _, prof_cols = profile_dataframe(data.frame, set(rs.null_values))
    result = validate(data.frame, rs, references, data.row_offset, data.row_reference)

    after, cleaned_path, change_log = None, None, None
    if clean:
        cleaned, change_log = remediate(data.frame, rs, data.row_offset)
        # Row references in the cleaned copy refer to the cleaned file, so re-validate it independently.
        after = validate(cleaned.reset_index(drop=True), rs, references, data.row_offset, data.row_reference)
        cleaned_path = write_dataframe(cleaned, out / f"{rs.dataset}_cleaned.csv")
        change_log.to_csv(out / "cleaning_log.csv", index=False)

    return _finish_run(
        rs,
        result,
        out=out,
        run_id=run_id,
        started=started,
        source_name=data.path.name,
        source_sha256=data.sha256,
        read_seconds=data.read_seconds,
        history=history,
        prof_cols=prof_cols,
        after=after,
        change_log=change_log,
        cleaned_path=cleaned_path,
        ruleset_label=ruleset_label,
    )


def _finish_run(
    rs: RuleSet,
    result: ValidationResult,
    *,
    out: Path,
    run_id: str,
    started: datetime,
    source_name: str,
    source_sha256: str,
    read_seconds: float | None,
    history: HistoryStore | None,
    prof_cols: pd.DataFrame | None,
    after: ValidationResult | None = None,
    change_log: pd.DataFrame | None = None,
    cleaned_path: Path | None = None,
    ruleset_label: str = "",
) -> RunOutput:
    """Write report/exceptions/summary, record history, and build the RunOutput (shared by both paths)."""
    meta = {
        "run_id": run_id,
        "started_at": started.isoformat(timespec="seconds"),
        "source_file": source_name,
        "source_sha256": source_sha256,
        "ruleset": ruleset_label or rs.dataset,
        "ruleset_sha256": _ruleset_hash(rs),
    }
    summary = result.summary() | {
        "run_id": run_id,
        "started_at": meta["started_at"],
        "source_file": source_name,
        "source_sha256": source_sha256,
        "read_seconds": round(read_seconds, 3) if read_seconds is not None else None,
    }
    alerts: list[dict] = []
    hist_df = None
    if history is not None:
        history.record(run_id, meta["started_at"], summary, result.rule_results, meta)
        alerts = regression_check(history, rs.dataset, run_id)
        hist_df = history.runs(rs.dataset)
        meta["has_previous"] = len(hist_df) > 1
    summary["regression_alerts"] = alerts
    if after is not None:
        summary["after_cleaning"] = {"score": round(after.score, 2), "issues_total": len(after.issues), "changes_applied": len(change_log)}

    report = write_report(out / "report.xlsx", result, meta, prof_cols, hist_df, alerts, change_log, after)
    result.issues.to_csv(out / "exceptions.csv", index=False)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    log.info("run complete", extra={"run_id": run_id, "dataset": rs.dataset, "score": summary["score"], "report": str(report)})
    return RunOutput(run_id, rs.dataset, result, out, report, summary, alerts, cleaned_path, after)


def run_file(
    path: Path,
    ruleset_path: Path,
    output_dir: Path,
    history_path: Path | None = None,
    references: dict[str, Path] | None = None,
    clean: bool = False,
    engine: str = "pandas",
    chunk_size: int | None = None,
) -> RunOutput:
    if chunk_size is not None:
        if clean:
            raise ValueError(
                "chunked validation does not support --clean: remediation needs the whole frame; run without --chunk-size for safe fixes"
            )
        if engine == "polars":
            raise ValueError("chunked validation reads chunks with pandas; --engine polars is not supported with --chunk-size")
        return run_file_chunked(path, ruleset_path, output_dir, history_path, references, chunk_size)
    rs = load_ruleset(ruleset_path)
    data = read_dataset(path, rs.dataset, engine=engine)
    refs = {name: read_dataset(p, name).frame for name, p in (references or {}).items()}
    store = HistoryStore(history_path) if history_path else None
    return run_one(data, rs, output_dir, store, refs, clean, ruleset_label=Path(ruleset_path).name)


def run_file_chunked(
    path: Path,
    ruleset_path: Path,
    output_dir: Path,
    history_path: Path | None = None,
    references: dict[str, Path] | None = None,
    chunk_size: int = 50_000,
) -> RunOutput:
    """Validate a chunkable file without loading it whole. Foreign-key keys are collected
    by streaming only the referenced column. Profiling and `--clean` remediation remain
    whole-frame features, so the report has no Column Profile sheet in this mode."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in CHUNKABLE:
        raise ValueError(f"{suffix} files cannot be validated chunked; use the in-memory reader for this format (chunkable: {sorted(CHUNKABLE)})")
    if chunk_size is None or int(chunk_size) < 1:
        raise ValueError(f"chunk_size must be a positive integer, got {chunk_size!r}")
    rs = load_ruleset(ruleset_path)
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(UTC)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    out = output_dir / rs.dataset / f"{stamp}_{run_id}"
    out.mkdir(parents=True, exist_ok=True)
    if out.resolve() == path.parent.resolve():
        raise ValueError("output directory must differ from the input file's directory")

    fk_keys: dict[tuple[str, str], set[str]] = {}
    for rule in rs.rules:
        if isinstance(rule, ForeignKeyRule):
            ref_path = (references or {}).get(rule.reference_dataset)
            if ref_path is not None and rule.reference_column in dataset_columns(ref_path):
                fk_keys[(rule.reference_dataset, rule.reference_column)] = collect_reference_keys(ref_path, rule.reference_column, int(chunk_size))
    row_offset = HEADER_OFFSET[suffix]
    row_reference = "spreadsheet row (header = row 1)" if row_offset == 2 else "record number (1-based)"
    result = validate_chunked(
        iter_dataset_chunks(path, int(chunk_size)),
        rs,
        reference_keys=fk_keys,
        row_offset=row_offset,
        row_reference=row_reference,
        chunk_size=int(chunk_size),
    )
    store = HistoryStore(history_path) if history_path else None
    return _finish_run(
        rs,
        result,
        out=out,
        run_id=run_id,
        started=started,
        source_name=path.name,
        source_sha256=file_sha256(path),
        read_seconds=None,
        history=store,
        prof_cols=None,
        ruleset_label=Path(ruleset_path).name,
    )


def run_manifest(
    manifest_path: Path, output_dir: Path, history_path: Path | None = None, clean: bool = False, base_dir: Path | None = None
) -> list[RunOutput]:
    """Validate several related datasets; each is available to the others as a foreign-key reference."""
    manifest = Manifest.load(manifest_path)
    base = base_dir or Path.cwd()
    loaded = {e.name: (read_dataset(base / e.path, e.name), load_ruleset(base / e.ruleset), e.ruleset) for e in manifest.datasets}
    refs = {name: d.frame for name, (d, _, _) in loaded.items()}
    store = HistoryStore(history_path) if history_path else None
    outputs = []
    for name, (data, rs, rs_path) in loaded.items():
        try:
            outputs.append(run_one(data, rs, output_dir, store, refs, clean, ruleset_label=Path(rs_path).name))
        except Exception:
            log.exception("dataset failed; continuing with the rest of the batch", extra={"dataset": name})
    return outputs
