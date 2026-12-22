"""Command-line interface: `dqp <command>`."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dqp.logging_setup import configure_logging

log = logging.getLogger("dqp")
DEFAULT_OUT = Path(os.getenv("DQP_OUTPUT_DIR", "reports"))
DEFAULT_HISTORY = Path(os.getenv("DQP_HISTORY_DB", "data/dq_history.sqlite"))


def _print_summary(s: dict) -> None:
    status = "PASS" if s["passed"] else "FAIL"
    print(
        f"{s['dataset']:<12} score={s['score']:6.2f} {status}  rows={s['rows']:,}  issues={s['issues_total']:,}  "
        f"clean_rows={s['clean_row_rate']:.1%}  {s['issues_by_severity']}"
    )
    for a in s.get("regression_alerts", []):
        print(f"  REGRESSION {a['type']} {a['rule_id']}: {a['message']}")
    if "after_cleaning" in s:
        print(f"  after safe fixes: score={s['after_cleaning']['score']} changes={s['after_cleaning']['changes_applied']}")


def cmd_profile(a: argparse.Namespace) -> int:
    from dqp.io import read_dataset
    from dqp.profiling import profile_dataframe, suggest_ruleset

    data = read_dataset(a.path, engine=a.engine)
    overview, cols = profile_dataframe(data.frame)
    print(json.dumps(overview, indent=2, default=str))
    print(cols.drop(columns=["categories"]).to_string(index=False))
    if a.suggest:
        target = Path(a.suggest)
        if target.exists():
            raise FileExistsError(f"refusing to overwrite {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(suggest_ruleset(data.name, overview, cols), encoding="utf-8")
        print(f"draft ruleset written to {target} - review it before use")
    return 0


def cmd_validate(a: argparse.Namespace) -> int:
    from dqp.pipeline import run_file

    refs = dict(r.split("=", 1) for r in a.ref) if a.ref else {}
    out = run_file(
        Path(a.path),
        Path(a.ruleset),
        Path(a.output),
        None if a.no_history else Path(a.history),
        {k: Path(v) for k, v in refs.items()},
        clean=a.clean,
        engine=a.engine,
        chunk_size=a.chunk_size,
    )
    _print_summary(out.summary)
    print(f"report: {out.report_path}")
    return 0 if out.summary["passed"] or not a.fail_on_error else 2


def cmd_batch(a: argparse.Namespace) -> int:
    from dqp.pipeline import run_manifest

    outs = run_manifest(Path(a.manifest), Path(a.output), None if a.no_history else Path(a.history), clean=a.clean)
    for o in outs:
        _print_summary(o.summary)
        print(f"  report: {o.report_path}")
    failed = [o for o in outs if not o.summary["passed"]]
    return 2 if a.fail_on_error and failed else 0


def cmd_history(a: argparse.Namespace) -> int:
    from dqp.history import HistoryStore

    runs = HistoryStore(Path(a.history)).runs(a.dataset)
    print(runs[["started_at", "dataset", "run_id", "rows", "score", "passed", "issues_total"]].to_string(index=False))
    return 0


def cmd_demo(a: argparse.Namespace) -> int:
    from dqp.demo_data import generate

    truth = generate(Path(a.output))
    n = sum(len(rows) for name in ("customers", "orders") for rows in truth[name].values())
    print(f"synthetic demo data written to {a.output} ({n} injected defect rows; see ground_truth.json)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dqp", description="Automated Data Quality Platform")
    sub = p.add_subparsers(dest="command", required=True)

    pr = sub.add_parser("profile", help="profile a dataset and optionally draft a ruleset")
    pr.add_argument("path")
    pr.add_argument("--suggest", metavar="RULESET.yaml", help="write a draft ruleset (never overwrites)")
    pr.add_argument("--engine", choices=["pandas", "polars"], default="pandas")
    pr.set_defaults(func=cmd_profile)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--output", default=str(DEFAULT_OUT), help="report directory (default: reports/)")
    common.add_argument("--history", default=str(DEFAULT_HISTORY), help="SQLite quality-history database")
    common.add_argument("--no-history", action="store_true")
    common.add_argument("--clean", action="store_true", help="also write a cleaned copy with safe fixes and re-validate it")
    common.add_argument("--fail-on-error", action="store_true", help="exit 2 if a dataset fails its threshold (for CI)")

    v = sub.add_parser("validate", parents=[common], help="validate one file against a ruleset")
    v.add_argument("path")
    v.add_argument("--ruleset", required=True)
    v.add_argument("--ref", action="append", metavar="NAME=PATH", help="reference dataset for foreign keys")
    v.add_argument("--engine", choices=["pandas", "polars"], default="pandas")
    v.add_argument(
        "--chunk-size",
        type=int,
        default=None,
        metavar="N",
        help="validate in chunks of N rows without loading the whole file (csv/tsv/parquet/jsonl; not with --clean)",
    )
    v.set_defaults(func=cmd_validate)

    b = sub.add_parser("batch", parents=[common], help="validate the datasets listed in a manifest")
    b.add_argument("manifest")
    b.set_defaults(func=cmd_batch)

    h = sub.add_parser("history", help="show quality history")
    h.add_argument("--history", default=str(DEFAULT_HISTORY))
    h.add_argument("--dataset")
    h.set_defaults(func=cmd_history)

    d = sub.add_parser("demo", help="generate the synthetic demo datasets")
    d.add_argument("--output", default="data/demo")
    d.set_defaults(func=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    configure_logging(os.getenv("DQP_LOG_LEVEL", "WARNING"), os.getenv("DQP_LOG_FORMAT", "json"))
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:  # CLI boundary
        log.error("command %s failed: %s", args.command, exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
