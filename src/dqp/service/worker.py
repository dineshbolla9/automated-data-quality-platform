"""Background validation runs.

Runs are queued in PostgreSQL (`dq_runs`) and claimed with `FOR UPDATE SKIP LOCKED`, one running
run per workspace. Each run calls the same engine as the command line (`dqp.pipeline.run_one`)
with the history in PostgreSQL. Runs as a thread in the API (default) or as a separate process.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import select, text

from dqp.config import ruleset_from_text
from dqp.io import read_dataset
from dqp.pipeline import run_one
from dqp.service.history_pg import PostgresHistory
from dqp.service.models import Ruleset, Run, Upload, Workspace
from dqp.service.settings import ServiceSettings
from dqp.service.storage import WorkspaceFiles
from saas_core.db import Database

log = logging.getLogger(__name__)

CLAIM_SQL = text(
    """
    select j.id from dq_runs j
    where j.status = 'queued'
      and not exists (select 1 from dq_runs r where r.workspace_id = j.workspace_id and r.status = 'running')
    order by j.created_at
    limit 1
    for update skip locked
    """
)


class RunInputError(ValueError):
    """The run cannot start: missing upload or ruleset, or the original file was deleted."""


def _execute(session, run: Run, files: WorkspaceFiles) -> None:
    upload = session.get(Upload, run.upload_id) if run.upload_id else None
    rules = session.get(Ruleset, run.ruleset_id) if run.ruleset_id else None
    if upload is None or upload.org_id != run.org_id:
        raise RunInputError("The uploaded file for this run no longer exists.")
    if upload.original_deleted_at:
        raise RunInputError("The uploaded file was deleted under the retention policy.")
    if rules is None or rules.org_id != run.org_id:
        raise RunInputError("The ruleset for this run no longer exists.")
    rs = ruleset_from_text(rules.yaml)
    data = read_dataset(files.upload_path(upload.stored_name), rs.dataset)
    out = run_one(data, rs, files.runs, PostgresHistory(session, run), references=None, clean=run.clean, ruleset_label=f"version {rules.version}")
    run.output_dir = str(out.output_dir.relative_to(files.runs))
    run.summary = out.summary
    run.alerts = out.alerts
    # the engine names the uploaded copy by its stored name; show the person's file name instead
    run.source_file = upload.filename


def run_once(db: Database, svc: ServiceSettings) -> bool:
    """Claim and execute one queued run. Returns False when there was nothing to do."""
    with db.sync_session() as session:
        run_id = session.execute(CLAIM_SQL).scalar_one_or_none()
        if run_id is None:
            session.rollback()
            return False
        run = session.get(Run, run_id)
        run.status, run.started_at = "running", datetime.now(UTC)
        session.commit()

    with db.sync_session() as session:
        run = session.get(Run, run_id)
        ws = session.get(Workspace, run.workspace_id)
        files = WorkspaceFiles(svc.data_dir, ws.org_id, ws.id)
        files.ensure()
        before = {p for p in files.runs.rglob("*") if p.is_dir()}
        try:
            _execute(session, run, files)
            run.status = "succeeded"
        except Exception as exc:  # recorded on the run; partial results and output files are discarded
            expected = isinstance(exc, RunInputError | ValidationError | ValueError)
            (log.warning if expected else log.exception)("run failed", extra={"run_id": str(run_id)})
            session.rollback()
            for p in sorted({p for p in files.runs.rglob("*") if p.is_dir()} - before, key=lambda p: len(p.parts)):
                shutil.rmtree(p, ignore_errors=True)
            run = session.get(Run, run_id)
            message = str(exc) if expected else f"{type(exc).__name__}: {exc}"
            run.status, run.error = "failed", message[:4000]
        run.finished_at = datetime.now(UTC)
        session.commit()
    return True


def purge_expired_originals(db: Database, svc: ServiceSettings) -> int:
    removed, now = 0, datetime.now(UTC)
    with db.sync_session() as session:
        rows = session.execute(
            select(Upload, Workspace)
            .join(Workspace, Workspace.id == Upload.workspace_id)
            .where(Workspace.retention_days.is_not(None), Upload.original_deleted_at.is_(None))
        ).all()
        for up, ws in rows:
            if up.created_at > now - timedelta(days=ws.retention_days):
                continue
            busy = session.scalar(select(Run.id).where(Run.upload_id == up.id, Run.status.in_(["queued", "running"])).limit(1))
            if busy:
                continue
            path = WorkspaceFiles(svc.data_dir, ws.org_id, ws.id).upload_path(up.stored_name)
            if path.exists():
                path.chmod(0o600)
                path.unlink()
            up.original_deleted_at = now
            removed += 1
        session.commit()
    return removed


class WorkerThread(threading.Thread):
    def __init__(self, db: Database, svc: ServiceSettings) -> None:
        super().__init__(name="dq-worker", daemon=True)
        self.db, self.svc = db, svc
        self.stop_event = threading.Event()
        self._last_purge = 0.0

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                if time.monotonic() - self._last_purge > 3600:
                    purge_expired_originals(self.db, self.svc)
                    self._last_purge = time.monotonic()
                if not run_once(self.db, self.svc):
                    self.stop_event.wait(self.svc.worker_poll_seconds)
            except Exception:
                log.exception("worker loop error")
                self.stop_event.wait(self.svc.worker_poll_seconds)
