"""Measure read / profile / validate / report times on synthetic files of increasing size.

Usage: python scripts/benchmark.py [rows ...]   (default: 100000 500000 1000000)
Writes docs/performance.md with the measured results for this machine.
"""

from __future__ import annotations

import platform
import resource
import sys
import tempfile
import time
from pathlib import Path

from dqp.config import load_ruleset
from dqp.demo_data import make_large_customers
from dqp.engine import validate
from dqp.io import read_dataset
from dqp.profiling import profile_dataframe
from dqp.report_excel import write_report

ROOT = Path(__file__).resolve().parents[1]


def timed(fn):
    start = time.perf_counter()
    value = fn()
    return value, time.perf_counter() - start


def main() -> None:
    sizes = [int(a) for a in sys.argv[1:]] or [100_000, 500_000, 1_000_000]
    rs = load_ruleset(ROOT / "rulesets" / "customers.yaml")
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in sizes:
            path = make_large_customers(Path(tmp) / f"c_{n}.csv", n)
            mb = path.stat().st_size / 1e6
            _, t_pd = timed(lambda p=path: read_dataset(p, engine="pandas"))
            data, t_pl = timed(lambda p=path: read_dataset(p, engine="polars"))
            _, t_prof = timed(lambda d=data: profile_dataframe(d.frame))
            result, t_val = timed(lambda d=data: validate(d.frame, rs))
            _, t_rep = timed(lambda r=result, p=path, n=n: write_report(Path(tmp) / f"r_{n}.xlsx", r, {"source_file": p.name}))
            rows.append((n, mb, t_pd, t_pl, t_prof, t_val, t_rep, len(result.issues)))
            print(
                f"{n:>9,} rows {mb:7.1f} MB  read pandas {t_pd:6.2f}s polars {t_pl:6.2f}s  profile {t_prof:6.2f}s  "
                f"validate {t_val:6.2f}s  report {t_rep:6.2f}s  issues {len(result.issues):,}"
            )
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3)
    lines = [
        "# Performance measurements",
        "",
        f"Measured with `python scripts/benchmark.py` on {platform.system()} {platform.machine()}, Python {platform.python_version()}.",
        "Synthetic customer files (10 columns, ~1% invalid emails and unexpected segments) validated against `rulesets/customers.yaml`",
        "(18 column and table checks). Times are wall-clock seconds for a single run.",
        "",
        "| Rows | CSV size (MB) | Read – pandas | Read – Polars | Profile | Validate | Excel report | Issues found |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    lines += [f"| {n:,} | {mb:.1f} | {a:.2f} | {b:.2f} | {c:.2f} | {d:.2f} | {e:.2f} | {i:,} |" for n, mb, a, b, c, d, e, i in rows]
    lines += [
        "",
        f"Peak resident memory of the benchmark process: {peak_mb:,.0f} MB.",
        "",
        "The Excel report caps each detail sheet at 200,000 rows; the full exception list is always written to `exceptions.csv`.",
    ]
    (ROOT / "docs" / "performance.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
