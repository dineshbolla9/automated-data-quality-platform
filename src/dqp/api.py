"""REST API (FastAPI): upload a dataset, validate it, download the Excel report.

Run:  uvicorn dqp.api:app --port 8000   (interactive docs at /docs)

Security notes: uploads are size-limited, stored under random names in a
private working directory, and only allow-listed file types are accepted.
Report downloads are looked up by run id (validated format), never by a
client-supplied path.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from dqp.config import load_ruleset, ruleset_from_text
from dqp.history import HistoryStore
from dqp.io import SUPPORTED, read_dataset
from dqp.pipeline import run_one
from dqp.profiling import profile_dataframe

RULESET_DIR = Path(os.getenv("DQP_RULESET_DIR", "rulesets"))
OUTPUT_DIR = Path(os.getenv("DQP_OUTPUT_DIR", "reports"))
UPLOAD_DIR = Path(os.getenv("DQP_UPLOAD_DIR", "data/uploads"))
HISTORY_DB = Path(os.getenv("DQP_HISTORY_DB", "data/dq_history.sqlite"))
MAX_UPLOAD_MB = float(os.getenv("DQP_MAX_UPLOAD_MB", "50"))
RUN_ID = re.compile(r"^[0-9a-f]{12}$")
NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

app = FastAPI(
    title="Automated Data Quality Platform",
    version="1.0.0",
    description="Profile and validate tabular datasets against configurable rulesets; download Excel exception reports.",
)


def _save_upload(upload: UploadFile) -> Path:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in SUPPORTED:
        raise HTTPException(415, f"unsupported file type {suffix!r}; allowed: {sorted(SUPPORTED)}")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"
    limit = int(MAX_UPLOAD_MB * 1024 * 1024)
    written = 0
    with target.open("wb") as out:
        while chunk := upload.file.read(1 << 20):
            written += len(chunk)
            if written > limit:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(413, f"file larger than {MAX_UPLOAD_MB:g} MB")
            out.write(chunk)
    return target


def _ruleset(name: str | None, yaml_file: UploadFile | None):
    if yaml_file is not None:
        try:
            return ruleset_from_text(yaml_file.file.read().decode("utf-8")), yaml_file.filename or "uploaded"
        except Exception as exc:
            raise HTTPException(422, f"invalid ruleset: {exc}") from exc
    if not name or not NAME.fullmatch(name):
        raise HTTPException(422, "provide 'ruleset' (name of a server ruleset) or upload 'ruleset_file'")
    path = RULESET_DIR / f"{name}.yaml"
    if not path.is_file():
        raise HTTPException(404, f"ruleset {name!r} not found")
    return load_ruleset(path), path.name


def _run_dir(run_id: str) -> Path:
    if not RUN_ID.fullmatch(run_id):
        raise HTTPException(422, "invalid run id")
    matches = list(OUTPUT_DIR.glob(f"*/*_{run_id}"))
    if not matches:
        raise HTTPException(404, "run not found")
    return matches[0]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/rulesets")
def list_rulesets() -> list[dict]:
    out = []
    for p in sorted(RULESET_DIR.glob("*.yaml")):
        try:
            rs = load_ruleset(p)
        except Exception:  # noqa: S112 - manifests and invalid files are not rulesets
            continue
        out.append({"name": p.stem, "dataset": rs.dataset, "description": rs.description, "columns": list(rs.columns)})
    return out


@app.post("/profile")
def profile(file: Annotated[UploadFile, File(description="CSV, TSV, XLSX, Parquet, JSON or JSONL")]) -> dict:
    path = _save_upload(file)
    try:
        data = read_dataset(path, Path(file.filename or "upload").stem)
        overview, cols = profile_dataframe(data.frame)
        return {"overview": overview, "columns": cols.where(cols.notna(), None).to_dict(orient="records")}
    finally:
        path.unlink(missing_ok=True)


@app.post("/validate")
def validate_upload(
    file: Annotated[UploadFile, File(description="dataset to validate")],
    ruleset: Annotated[str | None, Form(description="name of a server-side ruleset, e.g. 'customers'")] = None,
    ruleset_file: Annotated[UploadFile | None, File(description="or upload a ruleset YAML")] = None,
    reference_files: Annotated[list[UploadFile] | None, File(description="reference datasets for foreign keys; name = file stem")] = None,
    clean: Annotated[bool, Form()] = False,
) -> dict:
    rs, label = _ruleset(ruleset, ruleset_file)
    path = _save_upload(file)
    ref_paths: list[Path] = []
    try:
        refs = {}
        for ref in reference_files or []:
            p = _save_upload(ref)
            ref_paths.append(p)
            refs[Path(ref.filename or "").stem] = read_dataset(p).frame
        data = read_dataset(path, rs.dataset)
        data = replace(data, path=Path(Path(file.filename or path.name).name))  # report the client's file name, not the temp name
        out = run_one(data, rs, OUTPUT_DIR, HistoryStore(HISTORY_DB), refs, clean, ruleset_label=label)
    finally:
        for p in [path, *ref_paths]:
            p.unlink(missing_ok=True)
    preview = out.result.issues.head(50).astype(str).to_dict(orient="records")
    return {
        "summary": out.summary,
        "rule_results": out.result.rule_results.to_dict(orient="records"),
        "issues_preview": preview,
        "report_url": f"/reports/{out.run_id}",
        "exceptions_url": f"/reports/{out.run_id}/exceptions.csv",
        "cleaned_url": f"/reports/{out.run_id}/cleaned.csv" if out.cleaned_path else None,
    }


@app.get("/reports/{run_id}")
def download_report(run_id: str) -> FileResponse:
    d = _run_dir(run_id)
    return FileResponse(
        d / "report.xlsx",
        filename=f"dq_report_{d.parent.name}_{run_id}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/reports/{run_id}/exceptions.csv")
def download_exceptions(run_id: str) -> FileResponse:
    d = _run_dir(run_id)
    return FileResponse(d / "exceptions.csv", filename=f"exceptions_{run_id}.csv", media_type="text/csv")


@app.get("/reports/{run_id}/cleaned.csv")
def download_cleaned(run_id: str) -> FileResponse:
    d = _run_dir(run_id)
    files = list(d.glob("*_cleaned.csv"))
    if not files:
        raise HTTPException(404, "no cleaned copy for this run (validate with clean=true)")
    return FileResponse(files[0], filename=files[0].name, media_type="text/csv")


@app.get("/history")
def history(dataset: Annotated[str | None, Query(max_length=64)] = None, limit: Annotated[int, Query(ge=1, le=1000)] = 100) -> list[dict]:
    if not HISTORY_DB.exists():
        return []
    runs = HistoryStore(HISTORY_DB).runs(dataset, limit)
    return runs.to_dict(orient="records")
