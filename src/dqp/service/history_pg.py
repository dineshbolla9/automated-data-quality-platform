"""Run history in PostgreSQL with the same interface as the command line's SQLite `HistoryStore`.

The engine (`dqp.pipeline.run_one`) records each run and calls `regression_check`, which asks for
the previous run and the per-rule failure counts. This class answers from `dq_runs` and
`dq_rule_results`, scoped to one workspace of one organisation, so the engine is unchanged.
"""

from __future__ import annotations

import json

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from dqp.service.models import RuleResult, Run

RUN_COLUMNS = [
    "run_id", "dataset", "source_file", "source_sha256", "ruleset_sha256", "started_at", "rows", "score", "clean_row_rate", "passed",
    "issues_total", "issues_critical", "issues_high", "issues_medium", "issues_low", "dimension_scores", "seconds",
]  # fmt: skip


class PostgresHistory:
    def __init__(self, session: Session, run: Run) -> None:
        self.session, self.run = session, run

    def record(self, run_id: str, started_at: str, summary: dict, rule_results: pd.DataFrame, meta: dict) -> None:
        r, sev = self.run, summary["issues_by_severity"]
        r.engine_run_id = run_id
        r.source_file, r.source_sha256, r.ruleset_sha256 = meta.get("source_file"), meta.get("source_sha256"), meta.get("ruleset_sha256")
        r.rows, r.score, r.clean_row_rate, r.passed = summary["rows"], summary["score"], summary["clean_row_rate"], bool(summary["passed"])
        r.issues_total = summary["issues_total"]
        r.issues_critical, r.issues_high, r.issues_medium, r.issues_low = sev["critical"], sev["high"], sev["medium"], sev["low"]
        r.dimension_scores, r.seconds = summary["dimension_scores"], summary["seconds"]
        for row in rule_results.itertuples():
            cols = row.columns if isinstance(row.columns, str) else ", ".join(map(str, row.columns or []))
            self.session.add(
                RuleResult(
                    run_id=r.id, rule_id=str(row.rule_id)[:200], org_id=r.org_id, rule_type=row.rule_type, category=row.category,
                    dimension=row.dimension, columns=cols[:500], severity=str(row.severity), evaluated=int(row.evaluated),
                    failed=int(row.failed), pass_rate=float(row.pass_rate), description=row.description,
                )
            )  # fmt: skip
        self.session.flush()

    def _scored(self):
        return select(Run).where(Run.workspace_id == self.run.workspace_id, Run.org_id == self.run.org_id, Run.engine_run_id.is_not(None))

    def runs(self, dataset: str | None = None, limit: int = 100) -> pd.DataFrame:
        rows = self.session.scalars(self._scored().order_by(Run.started_at.desc()).limit(limit)).all()
        data = [
            [
                x.engine_run_id, dataset, x.source_file, x.source_sha256, x.ruleset_sha256,
                x.started_at.isoformat(timespec="seconds") if x.started_at else None, x.rows, x.score, x.clean_row_rate, int(bool(x.passed)),
                x.issues_total, x.issues_critical, x.issues_high, x.issues_medium, x.issues_low, json.dumps(x.dimension_scores or {}), x.seconds,
            ]
            for x in rows
        ]  # fmt: skip
        return pd.DataFrame(data, columns=RUN_COLUMNS)

    def rule_results(self, run_id: str) -> pd.DataFrame:
        run = self.session.scalars(self._scored().where(Run.engine_run_id == run_id)).one()
        rows = self.session.scalars(select(RuleResult).where(RuleResult.run_id == run.id, RuleResult.org_id == run.org_id)).all()
        return pd.DataFrame(
            [[run_id, x.rule_id, x.category, x.severity, x.evaluated, x.failed, x.pass_rate] for x in rows],
            columns=["run_id", "rule_id", "category", "severity", "evaluated", "failed", "pass_rate"],
        )

    def previous_run(self, dataset: str, before_run_id: str) -> str | None:
        current = self.session.scalars(self._scored().where(Run.engine_run_id == before_run_id)).one()
        prev = self.session.scalars(
            self._scored().where(Run.id != current.id, Run.started_at <= current.started_at).order_by(Run.started_at.desc()).limit(1)
        ).first()
        return prev.engine_run_id if prev else None
