"""Workspace, upload, ruleset, run, issue, download and history endpoints.

Every query filters by the caller's organisation (`ctx.org_id`); other organisations' ids return 404.
Uploaded originals are stored read-only and never modified; derived files (cleaned copies, reports)
are written next to each run.
"""

from __future__ import annotations

import hashlib
import math
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from dqp.config import RuleSet, ruleset_from_text
from dqp.io import SUPPORTED, read_dataset
from dqp.profiling import profile_dataframe, suggest_ruleset
from dqp.service.models import RuleResult, Ruleset, Run, Upload, Workspace
from dqp.service.settings import ROOT, ServiceSettings
from dqp.service.storage import WorkspaceFiles
from saas_core.audit import audit, request_ip
from saas_core.core import Core
from saas_core.rbac import OrgContext

CHUNK = 1024 * 1024
MAX_RULESET_CHARS = 200_000
DATASET_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
SAMPLE_RULESET = ROOT / "rulesets" / "customers.yaml"
# files a run may produce; anything else is refused
RUN_FILES = {
    "report.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "exceptions.csv": "text/csv",
    "summary.json": "application/json",
    "cleaning_log.csv": "text/csv",
    "cleaned.csv": "text/csv",
}


# ---- schemas ---------------------------------------------------------------------------------------


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    clear_retention: bool = False


class LatestRun(BaseModel):
    id: uuid.UUID
    status: str
    score: float | None
    passed: bool | None
    issues_total: int | None
    created_at: datetime


class WorkspaceOut(BaseModel):
    id: uuid.UUID
    name: str
    retention_days: int | None
    created_at: datetime
    ruleset_version: int | None
    dataset_name: str | None
    uploads: int
    latest_run: LatestRun | None


class UploadOut(BaseModel):
    id: uuid.UUID
    filename: str
    sha256: str
    size_bytes: int
    columns: list[str]
    rows_read: int
    created_at: datetime
    original_deleted_at: datetime | None


class RulesetIn(BaseModel):
    yaml: str = Field(min_length=1, max_length=MAX_RULESET_CHARS)
    note: str | None = Field(default=None, max_length=300)


class RulesetCheckIn(BaseModel):
    yaml: str = Field(min_length=1, max_length=MAX_RULESET_CHARS)


class RulesetOut(BaseModel):
    id: uuid.UUID
    version: int
    yaml: str
    sha256: str
    note: str | None
    created_at: datetime
    dataset: str
    columns: int
    rules: int


class RunIn(BaseModel):
    upload_id: uuid.UUID
    clean: bool = False


class RunOut(BaseModel):
    id: uuid.UUID
    status: str
    error: str | None
    clean: bool
    upload_id: uuid.UUID | None
    ruleset_id: uuid.UUID | None
    ruleset_version: int | None
    source_file: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    rows: int | None
    score: float | None
    clean_row_rate: float | None
    passed: bool | None
    issues_total: int | None
    issues_critical: int | None
    issues_high: int | None
    issues_medium: int | None
    issues_low: int | None
    dimension_scores: dict | None
    seconds: float | None
    alerts: list | None


class RuleResultOut(BaseModel):
    rule_id: str
    rule_type: str | None
    category: str | None
    dimension: str | None
    columns: str | None
    severity: str | None
    evaluated: int
    failed: int
    pass_rate: float
    description: str | None


class RunDetail(RunOut):
    summary: dict | None
    rule_results: list[RuleResultOut]
    files: list[str]
    previous: RunOut | None


def safe_filename(name: str | None) -> str:
    base = (name or "upload").replace("\\", "/").rsplit("/", 1)[-1]
    base = re.sub(r"[^\w.\- ]+", "_", base).strip(" .") or "upload"
    return base[:200]


def parse_ruleset(text: str) -> RuleSet:
    """Validate YAML into a ruleset, with the extra limits the web service needs."""
    try:
        rs = ruleset_from_text(text)
    except yaml.YAMLError as exc:
        raise HTTPException(422, f"Not valid YAML: {exc}") from exc
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'ruleset'}: {e['msg']}" for e in exc.errors()[:8])
        raise HTTPException(422, f"Ruleset is not valid: {problems}") from exc
    except ValueError as exc:
        raise HTTPException(422, f"Ruleset is not valid: {exc}") from exc
    if not DATASET_NAME.match(rs.dataset):
        # the engine uses the name as a folder name for each run's output
        raise HTTPException(422, "Ruleset is not valid: 'dataset' must be 1-64 letters, digits, '_', '-' or '.', starting with a letter or digit")
    return rs


def _ruleset_out(r: Ruleset) -> RulesetOut:
    rs = ruleset_from_text(r.yaml)
    return RulesetOut(
        id=r.id,
        version=r.version,
        yaml=r.yaml,
        sha256=r.sha256,
        note=r.note,
        created_at=r.created_at,
        dataset=rs.dataset,
        columns=len(rs.columns),
        rules=len(rs.rules),
    )


def _run_out(run: Run, version: int | None) -> RunOut:
    return RunOut(**{f: getattr(run, f) for f in RunOut.model_fields if f != "ruleset_version"}, ruleset_version=version)


def _jsonable(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def build_router(core: Core, svc: ServiceSettings) -> APIRouter:
    r = APIRouter(prefix="/api/orgs/{org_id}/workspaces", tags=["data quality"])
    session_dep = Depends(core.db.session)

    def ctx_dep(permission: str):
        return Depends(core.org_context(permission))

    def act(ctx: OrgContext) -> dict:
        return {"org_id": ctx.org_id, "user_id": ctx.user_id, "api_key_id": ctx.api_key_id}

    def files_for(ws: Workspace) -> WorkspaceFiles:
        return WorkspaceFiles(svc.data_dir, ws.org_id, ws.id)

    async def get_ws(session: AsyncSession, ctx: OrgContext, ws_id: uuid.UUID) -> Workspace:
        ws = (await session.execute(select(Workspace).where(Workspace.id == ws_id, Workspace.org_id == ctx.org_id))).scalar_one_or_none()
        if ws is None:
            raise HTTPException(404, "Not found")
        return ws

    async def get_owned(session: AsyncSession, model, ctx: OrgContext, ws: Workspace, obj_id: uuid.UUID):
        obj = (
            await session.execute(select(model).where(model.id == obj_id, model.workspace_id == ws.id, model.org_id == ctx.org_id))
        ).scalar_one_or_none()
        if obj is None:
            raise HTTPException(404, "Not found")
        return obj

    async def latest_ruleset(session: AsyncSession, ws: Workspace) -> Ruleset | None:
        q = select(Ruleset).where(Ruleset.workspace_id == ws.id, Ruleset.org_id == ws.org_id).order_by(Ruleset.version.desc()).limit(1)
        return (await session.execute(q)).scalar_one_or_none()

    async def versions(session: AsyncSession, ws: Workspace) -> dict[uuid.UUID, int]:
        rows = await session.execute(select(Ruleset.id, Ruleset.version).where(Ruleset.workspace_id == ws.id, Ruleset.org_id == ws.org_id))
        return dict(rows.all())

    async def ws_out(session: AsyncSession, ws: Workspace) -> WorkspaceOut:
        rules = await latest_ruleset(session, ws)
        n_uploads = (
            await session.execute(select(func.count()).select_from(Upload).where(Upload.workspace_id == ws.id, Upload.org_id == ws.org_id))
        ).scalar_one()
        last = (
            await session.execute(select(Run).where(Run.workspace_id == ws.id, Run.org_id == ws.org_id).order_by(Run.created_at.desc()).limit(1))
        ).scalar_one_or_none()
        return WorkspaceOut(
            id=ws.id,
            name=ws.name,
            retention_days=ws.retention_days,
            created_at=ws.created_at,
            ruleset_version=rules.version if rules else None,
            dataset_name=ruleset_from_text(rules.yaml).dataset if rules else None,
            uploads=n_uploads,
            latest_run=LatestRun.model_validate(last, from_attributes=True) if last else None,
        )

    async def store_upload(session: AsyncSession, ctx: OrgContext, ws: Workspace, filename: str, chunks, request: Request) -> Upload:
        suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix not in SUPPORTED:
            raise HTTPException(400, f"Upload a {', '.join(sorted(SUPPORTED))} file")
        files = files_for(ws)
        await run_in_threadpool(files.ensure)
        up_id = uuid.uuid4()
        stored = f"{up_id.hex}{suffix}"
        path = files.upload_path(stored)
        digest, size, limit = hashlib.sha256(), 0, svc.max_upload_mb * 1024 * 1024
        with path.open("wb") as out:
            async for chunk in chunks:
                size += len(chunk)
                if size > limit:
                    out.close()
                    path.unlink(missing_ok=True)
                    raise HTTPException(413, f"File is larger than {svc.max_upload_mb} MB")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            path.unlink(missing_ok=True)
            raise HTTPException(400, "The file is empty")
        try:
            data = await run_in_threadpool(read_dataset, path, "upload")
        except Exception as exc:  # unreadable files are rejected, not stored
            path.unlink(missing_ok=True)
            raise HTTPException(400, f"Could not read the file: {exc}") from exc
        if data.frame.shape[1] == 0:
            path.unlink(missing_ok=True)
            raise HTTPException(400, "The file has no columns")
        path.chmod(0o440)  # originals are never modified
        up = Upload(
            id=up_id,
            org_id=ctx.org_id,
            workspace_id=ws.id,
            filename=filename,
            stored_name=stored,
            sha256=digest.hexdigest(),
            size_bytes=size,
            columns=list(data.frame.columns),
            rows_read=len(data.frame),
            uploaded_by=ctx.user_id,
        )
        session.add(up)
        audit(
            session,
            "upload.created",
            **act(ctx),
            target_type="upload",
            target_id=up.id,
            details={"filename": filename, "rows": up.rows_read, "sha256": up.sha256},
            ip=request_ip(request),
        )
        return up

    async def save_ruleset(session: AsyncSession, ctx: OrgContext, ws: Workspace, text: str, note: str | None, request: Request) -> Ruleset:
        parse_ruleset(text)
        sha = hashlib.sha256(text.encode()).hexdigest()
        current = await latest_ruleset(session, ws)
        if current is not None and current.sha256 == sha:
            return current
        rules = Ruleset(
            org_id=ctx.org_id,
            workspace_id=ws.id,
            version=(current.version + 1) if current else 1,
            yaml=text,
            sha256=sha,
            note=(note or "").strip() or None,
            created_by=ctx.user_id,
        )
        session.add(rules)
        await session.flush()
        audit(
            session,
            "ruleset.saved",
            **act(ctx),
            target_type="ruleset",
            target_id=rules.id,
            details={"workspace_id": str(ws.id), "version": rules.version, "sha256": sha},
            ip=request_ip(request),
        )
        return rules

    async def queue_run(session: AsyncSession, ctx: OrgContext, ws: Workspace, up: Upload, clean: bool, request: Request) -> Run:
        rules = await latest_ruleset(session, ws)
        if rules is None:
            raise HTTPException(409, "Save a ruleset for this workspace before running a check")
        if up.original_deleted_at:
            raise HTTPException(410, "The original file was deleted under the retention policy")
        run = Run(
            org_id=ctx.org_id, workspace_id=ws.id, upload_id=up.id, ruleset_id=rules.id, clean=clean, requested_by=ctx.user_id
        )  # fmt: skip
        session.add(run)
        await session.flush()
        audit(
            session,
            "run.requested",
            **act(ctx),
            target_type="run",
            target_id=run.id,
            details={"upload": up.filename, "ruleset_version": rules.version, "clean": clean},
            ip=request_ip(request),
        )
        return run

    # ---- workspaces -----------------------------------------------------------------------------

    @r.post("", response_model=WorkspaceOut, status_code=201)
    async def create_ws(body: WorkspaceIn, request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep):
        ws = Workspace(org_id=ctx.org_id, name=body.name.strip(), created_by=ctx.user_id)
        session.add(ws)
        await session.flush()
        audit(session, "workspace.created", **act(ctx), target_type="workspace", target_id=ws.id, details={"name": ws.name}, ip=request_ip(request))
        await session.commit()
        return await ws_out(session, ws)

    @r.post("/sample", response_model=WorkspaceOut, status_code=201)
    async def create_sample(request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep):
        """A workspace with the synthetic demo customers file (known defects) and its ruleset, and a first run queued."""
        from dqp.demo_data import generate

        ws = Workspace(org_id=ctx.org_id, name="Sample: customer master data", created_by=ctx.user_id)
        session.add(ws)
        await session.flush()
        audit(
            session,
            "workspace.created",
            **act(ctx),
            target_type="workspace",
            target_id=ws.id,
            details={"name": ws.name, "sample": True},
            ip=request_ip(request),
        )
        with tempfile.TemporaryDirectory() as tmp:
            await run_in_threadpool(generate, Path(tmp))
            content = (Path(tmp) / "customers.csv").read_bytes()

        async def one_chunk():
            yield content

        up = await store_upload(session, ctx, ws, "customers.csv", one_chunk(), request)
        await save_ruleset(session, ctx, ws, SAMPLE_RULESET.read_text(encoding="utf-8"), "Sample ruleset", request)
        await queue_run(session, ctx, ws, up, True, request)
        await session.commit()
        return await ws_out(session, ws)

    @r.get("", response_model=list[WorkspaceOut])
    async def list_ws(ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        rows = (await session.execute(select(Workspace).where(Workspace.org_id == ctx.org_id).order_by(Workspace.created_at))).scalars().all()
        return [await ws_out(session, w) for w in rows]

    @r.get("/{ws_id}", response_model=WorkspaceOut)
    async def get_one(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        return await ws_out(session, await get_ws(session, ctx, ws_id))

    @r.patch("/{ws_id}", response_model=WorkspaceOut)
    async def update_ws(
        ws_id: uuid.UUID, body: WorkspacePatch, request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        changes = {}
        for field in ("name", "retention_days"):
            value = getattr(body, field)
            if value is not None and value != getattr(ws, field):
                changes[field] = [getattr(ws, field), value]
                setattr(ws, field, value.strip() if isinstance(value, str) else value)
        if body.clear_retention and ws.retention_days is not None:
            changes["retention_days"] = [ws.retention_days, None]
            ws.retention_days = None
        if changes:
            audit(session, "workspace.updated", **act(ctx), target_type="workspace", target_id=ws.id, details=changes, ip=request_ip(request))
        await session.commit()
        return await ws_out(session, ws)

    @r.delete("/{ws_id}", status_code=204)
    async def delete_ws(ws_id: uuid.UUID, request: Request, ctx: OrgContext = ctx_dep("workspace:manage"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        running = (
            await session.execute(select(func.count()).select_from(Run).where(Run.workspace_id == ws.id, Run.status == "running"))
        ).scalar_one()
        if running:
            raise HTTPException(409, "A check is running in this workspace; delete it when the check has finished")
        await session.delete(ws)
        audit(session, "workspace.deleted", **act(ctx), target_type="workspace", target_id=ws.id, details={"name": ws.name}, ip=request_ip(request))
        await session.commit()
        await run_in_threadpool(files_for(ws).purge)

    # ---- uploads (original files) ----------------------------------------------------------------

    @r.post("/{ws_id}/uploads", response_model=UploadOut, status_code=201)
    async def upload(
        ws_id: uuid.UUID, request: Request, file: UploadFile = File(...), ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)

        async def chunks():
            while chunk := await file.read(CHUNK):
                yield chunk

        up = await store_upload(session, ctx, ws, safe_filename(file.filename), chunks(), request)
        await session.commit()
        return UploadOut.model_validate(up, from_attributes=True)

    @r.get("/{ws_id}/uploads", response_model=list[UploadOut])
    async def list_uploads(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        rows = (
            await session.execute(select(Upload).where(Upload.workspace_id == ws.id, Upload.org_id == ctx.org_id).order_by(Upload.created_at.desc()))
        ).scalars()
        return [UploadOut.model_validate(u, from_attributes=True) for u in rows]

    async def load_upload(session: AsyncSession, ctx: OrgContext, ws: Workspace, up_id: uuid.UUID):
        up = await get_owned(session, Upload, ctx, ws, up_id)
        if up.original_deleted_at:
            raise HTTPException(410, "The original file was deleted under the retention policy")
        data = await run_in_threadpool(read_dataset, files_for(ws).upload_path(up.stored_name), "upload")
        return up, data

    @r.get("/{ws_id}/uploads/{up_id}/preview")
    async def preview(ws_id: uuid.UUID, up_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        """The first rows exactly as read (all values as text), with the row reference used in reports."""
        ws = await get_ws(session, ctx, ws_id)
        _, data = await load_upload(session, ctx, ws, up_id)
        head = data.frame.head(20)
        return {
            "columns": list(data.frame.columns),
            "rows": [{"source_row": int(i) + data.row_offset, **row} for i, row in zip(head.index, head.to_dict(orient="records"), strict=True)],
            "rows_total": len(data.frame),
            "row_reference": data.row_reference,
        }

    @r.get("/{ws_id}/uploads/{up_id}/profile")
    async def profile(ws_id: uuid.UUID, up_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        _, data = await load_upload(session, ctx, ws, up_id)
        overview, columns = await run_in_threadpool(profile_dataframe, data.frame)
        return {"overview": overview, "columns": _jsonable(columns.drop(columns=["categories"], errors="ignore"))}

    @r.post("/{ws_id}/uploads/{up_id}/draft-ruleset")
    async def draft_ruleset(ws_id: uuid.UUID, up_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        """A starting ruleset inferred from the file's profile. Nothing is saved: a person reviews and saves it."""
        ws = await get_ws(session, ctx, ws_id)
        up, data = await load_upload(session, ctx, ws, up_id)
        overview, columns = await run_in_threadpool(profile_dataframe, data.frame)
        name = re.sub(r"[^A-Za-z0-9.\-]+", "_", Path(up.filename).stem).strip("_.-")[:64] or "dataset"
        if not name[0].isalnum():
            name = "d" + name[:63]
        return {"yaml": suggest_ruleset(name, overview, columns)}

    # ---- rulesets ------------------------------------------------------------------------------

    @r.get("/{ws_id}/ruleset", response_model=RulesetOut | None)
    async def get_ruleset(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        rules = await latest_ruleset(session, await get_ws(session, ctx, ws_id))
        return _ruleset_out(rules) if rules else None

    @r.get("/{ws_id}/rulesets", response_model=list[RulesetOut])
    async def list_rulesets(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        rows = (
            await session.execute(select(Ruleset).where(Ruleset.workspace_id == ws.id, Ruleset.org_id == ctx.org_id).order_by(Ruleset.version.desc()))
        ).scalars()
        return [_ruleset_out(x) for x in rows]

    @r.post("/{ws_id}/ruleset/check")
    async def check_ruleset(ws_id: uuid.UUID, body: RulesetCheckIn, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        """Validate YAML without saving it."""
        await get_ws(session, ctx, ws_id)
        try:
            rs = parse_ruleset(body.yaml)
        except HTTPException as exc:
            return {"valid": False, "error": exc.detail}
        return {"valid": True, "error": None, "dataset": rs.dataset, "columns": len(rs.columns), "rules": len(rs.rules)}

    @r.put("/{ws_id}/ruleset", response_model=RulesetOut)
    async def put_ruleset(
        ws_id: uuid.UUID, body: RulesetIn, request: Request, ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        rules = await save_ruleset(session, ctx, ws, body.yaml, body.note, request)
        await session.commit()
        return _ruleset_out(rules)

    # ---- runs ----------------------------------------------------------------------------------

    @r.post("/{ws_id}/runs", response_model=RunOut, status_code=202)
    async def start_run(
        ws_id: uuid.UUID, body: RunIn, request: Request, ctx: OrgContext = ctx_dep("data:write"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        up = await get_owned(session, Upload, ctx, ws, body.upload_id)
        run = await queue_run(session, ctx, ws, up, body.clean, request)
        await session.commit()
        return _run_out(run, (await versions(session, ws)).get(run.ruleset_id))

    @r.get("/{ws_id}/runs", response_model=list[RunOut])
    async def list_runs(
        ws_id: uuid.UUID, limit: int = Query(50, ge=1, le=500), ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        v = await versions(session, ws)
        rows = (
            await session.execute(select(Run).where(Run.workspace_id == ws.id, Run.org_id == ctx.org_id).order_by(Run.created_at.desc()).limit(limit))
        ).scalars()
        return [_run_out(x, v.get(x.ruleset_id)) for x in rows]

    def run_files(ws: Workspace, run: Run) -> list[str]:
        if not run.output_dir:
            return []
        out = files_for(ws).runs / run.output_dir
        names = [n for n in ("report.xlsx", "exceptions.csv", "summary.json", "cleaning_log.csv") if (out / n).is_file()]
        if any(out.glob("*_cleaned.csv")):
            names.append("cleaned.csv")
        return names

    @r.get("/{ws_id}/runs/{run_id}", response_model=RunDetail)
    async def get_run(ws_id: uuid.UUID, run_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        ws = await get_ws(session, ctx, ws_id)
        run = await get_owned(session, Run, ctx, ws, run_id)
        v = await versions(session, ws)
        results = (
            await session.execute(
                select(RuleResult)
                .where(RuleResult.run_id == run.id, RuleResult.org_id == ctx.org_id)
                .order_by(RuleResult.failed.desc(), RuleResult.rule_id)
            )
        ).scalars()
        prev = None
        if run.started_at and run.engine_run_id:
            prev = (
                await session.execute(
                    select(Run)
                    .where(
                        Run.workspace_id == ws.id,
                        Run.org_id == ctx.org_id,
                        Run.id != run.id,
                        Run.engine_run_id.is_not(None),
                        Run.started_at <= run.started_at,
                    )
                    .order_by(Run.started_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        return RunDetail(
            **_run_out(run, v.get(run.ruleset_id)).model_dump(),
            summary=run.summary,
            rule_results=[RuleResultOut.model_validate(x, from_attributes=True) for x in results],
            files=run_files(ws, run),
            previous=_run_out(prev, v.get(prev.ruleset_id)) if prev else None,
        )

    @r.get("/{ws_id}/runs/{run_id}/issues")
    async def issues(
        ws_id: uuid.UUID,
        run_id: uuid.UUID,
        severity: Literal["critical", "high", "medium", "low"] | None = None,
        rule_id: str | None = Query(None, max_length=200),
        column: str | None = Query(None, max_length=200),
        offset: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=500),
        ctx: OrgContext = ctx_dep("data:read"),
        session: AsyncSession = session_dep,
    ):
        """Row-level exceptions from the run, each pointing to its source row, filterable and paged."""
        ws = await get_ws(session, ctx, ws_id)
        run = await get_owned(session, Run, ctx, ws, run_id)
        if run.status != "succeeded" or not run.output_dir:
            raise HTTPException(409, "This run has no results")
        path = files_for(ws).run_file(run.output_dir, "exceptions.csv")
        df = await run_in_threadpool(pd.read_csv, path, dtype=str, keep_default_na=False)
        for col, value in (("severity", severity), ("rule_id", rule_id), ("column", column)):
            if value and col in df.columns:
                df = df[df[col] == value]
        page = df.iloc[offset : offset + limit]
        return {"total": len(df), "offset": offset, "limit": limit, "items": page.to_dict(orient="records")}

    @r.get("/{ws_id}/runs/{run_id}/files/{name}")
    async def download(
        ws_id: uuid.UUID, run_id: uuid.UUID, name: str, request: Request, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep
    ):
        ws = await get_ws(session, ctx, ws_id)
        run = await get_owned(session, Run, ctx, ws, run_id)
        if name not in RUN_FILES or name not in run_files(ws, run):
            raise HTTPException(404, "Not found")
        out = files_for(ws).runs / run.output_dir
        path = next(out.glob("*_cleaned.csv")) if name == "cleaned.csv" else files_for(ws).run_file(run.output_dir, name)
        path = files_for(ws).run_file(run.output_dir, path.name)  # re-check the resolved path stays inside the workspace
        stem = Path(run.source_file or "data").stem
        audit(session, "run.file_downloaded", **act(ctx), target_type="run", target_id=run.id, details={"file": name}, ip=request_ip(request))
        await session.commit()
        return FileResponse(path, media_type=RUN_FILES[name], filename=f"{stem}_{run.engine_run_id}_{name}")

    @r.get("/{ws_id}/history")
    async def history(ws_id: uuid.UUID, ctx: OrgContext = ctx_dep("data:read"), session: AsyncSession = session_dep):
        """Score and issue counts of every completed run, oldest first (the quality trend)."""
        ws = await get_ws(session, ctx, ws_id)
        v = await versions(session, ws)
        rows = (
            await session.execute(
                select(Run).where(Run.workspace_id == ws.id, Run.org_id == ctx.org_id, Run.status == "succeeded").order_by(Run.started_at).limit(500)
            )
        ).scalars()
        return [
            {
                "run_id": str(x.id),
                "started_at": x.started_at.isoformat() if x.started_at else None,
                "source_file": x.source_file,
                "ruleset_version": v.get(x.ruleset_id),
                "score": x.score,
                "passed": x.passed,
                "issues_total": x.issues_total,
                "issues_critical": x.issues_critical,
                "issues_high": x.issues_high,
                "clean_row_rate": x.clean_row_rate,
                "alerts": len(x.alerts or []),
            }
            for x in rows
        ]

    return r
