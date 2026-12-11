"""Quality history (data observability) in SQLite.

Each validation run stores its score, dimension scores, issue counts and the
per-rule failure counts. `regression_check` compares a run with the previous
run of the same dataset and flags score drops and newly failing rules.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    dataset TEXT NOT NULL,
    source_file TEXT,
    source_sha256 TEXT,
    ruleset_sha256 TEXT,
    started_at TEXT NOT NULL,
    rows INTEGER,
    score REAL,
    clean_row_rate REAL,
    passed INTEGER,
    issues_total INTEGER,
    issues_critical INTEGER,
    issues_high INTEGER,
    issues_medium INTEGER,
    issues_low INTEGER,
    dimension_scores TEXT,
    seconds REAL
);
CREATE TABLE IF NOT EXISTS rule_results (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    rule_id TEXT NOT NULL,
    category TEXT,
    severity TEXT,
    evaluated INTEGER,
    failed INTEGER,
    pass_rate REAL,
    PRIMARY KEY (run_id, rule_id)
);
CREATE INDEX IF NOT EXISTS ix_runs_dataset ON runs(dataset, started_at);
"""


class HistoryStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as con, con:
            con.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def record(self, run_id: str, started_at: str, summary: dict, rule_results: pd.DataFrame, meta: dict) -> None:
        sev = summary["issues_by_severity"]
        with closing(self._connect()) as con, con:
            con.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    summary["dataset"],
                    meta.get("source_file"),
                    meta.get("source_sha256"),
                    meta.get("ruleset_sha256"),
                    started_at,
                    summary["rows"],
                    summary["score"],
                    summary["clean_row_rate"],
                    int(summary["passed"]),
                    summary["issues_total"],
                    sev["critical"],
                    sev["high"],
                    sev["medium"],
                    sev["low"],
                    json.dumps(summary["dimension_scores"]),
                    summary["seconds"],
                ),
            )
            con.executemany(
                "INSERT INTO rule_results VALUES (?,?,?,?,?,?,?)",
                [(run_id, r.rule_id, r.category, r.severity, int(r.evaluated), int(r.failed), float(r.pass_rate)) for r in rule_results.itertuples()],
            )

    def runs(self, dataset: str | None = None, limit: int = 100) -> pd.DataFrame:
        sql = "SELECT * FROM runs" + (" WHERE dataset = ?" if dataset else "") + " ORDER BY started_at DESC LIMIT ?"  # noqa: S608 - fixed fragments, bound values
        params = (dataset, limit) if dataset else (limit,)
        with closing(self._connect()) as con:
            return pd.read_sql_query(sql, con, params=params)

    def rule_results(self, run_id: str) -> pd.DataFrame:
        with closing(self._connect()) as con:
            return pd.read_sql_query("SELECT * FROM rule_results WHERE run_id = ?", con, params=(run_id,))

    def previous_run(self, dataset: str, before_run_id: str) -> str | None:
        with closing(self._connect()) as con:
            row = con.execute(
                """SELECT run_id FROM runs WHERE dataset = ? AND run_id <> ?
                   AND started_at <= (SELECT started_at FROM runs WHERE run_id = ?)
                   ORDER BY started_at DESC LIMIT 1""",
                (dataset, before_run_id, before_run_id),
            ).fetchone()
        return row[0] if row else None


def regression_check(store: HistoryStore, dataset: str, run_id: str, score_tolerance: float = 0.5) -> list[dict]:
    """Compare a run with the previous run of the same dataset.

    Flags (a) an overall score drop larger than `score_tolerance` points and
    (b) rules that passed previously and now fail, or whose failure count grew.
    """
    prev = store.previous_run(dataset, run_id)
    if prev is None:
        return []
    runs = store.runs(dataset, limit=1000).set_index("run_id")
    alerts: list[dict] = []
    drop = runs.at[prev, "score"] - runs.at[run_id, "score"]
    if drop > score_tolerance:
        alerts.append(
            {
                "type": "score_drop",
                "rule_id": "",
                "previous": runs.at[prev, "score"],
                "current": runs.at[run_id, "score"],
                "message": f"quality score fell by {drop:.2f} points",
            }
        )
    cur = store.rule_results(run_id).set_index("rule_id")
    old = store.rule_results(prev).set_index("rule_id")
    for rule_id, row in cur.iterrows():
        before = int(old.at[rule_id, "failed"]) if rule_id in old.index else None
        if before is None:
            if row.failed > 0:
                alerts.append(
                    {
                        "type": "new_rule_failing",
                        "rule_id": rule_id,
                        "previous": None,
                        "current": int(row.failed),
                        "message": "rule not present in previous run and is failing",
                    }
                )
        elif before == 0 and row.failed > 0:
            alerts.append(
                {
                    "type": "newly_failing",
                    "rule_id": rule_id,
                    "previous": 0,
                    "current": int(row.failed),
                    "message": "rule passed in the previous run and now fails",
                }
            )
        elif row.failed > before:
            alerts.append(
                {
                    "type": "more_failures",
                    "rule_id": rule_id,
                    "previous": before,
                    "current": int(row.failed),
                    "message": f"failures increased from {before} to {int(row.failed)}",
                }
            )
    return alerts
