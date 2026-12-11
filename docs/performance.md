# Performance measurements

Measured with `python scripts/benchmark.py` on Darwin arm64, Python 3.13.17.
Synthetic customer files (10 columns, ~1% invalid emails and unexpected segments) validated against `rulesets/customers.yaml`
(18 column and table checks). Times are wall-clock seconds for a single run.

| Rows | CSV size (MB) | Read – pandas | Read – Polars | Profile | Validate | Excel report | Issues found |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 100,000 | 10.6 | 0.14 | 0.16 | 0.91 | 0.30 | 0.15 | 2,054 |
| 500,000 | 53.3 | 0.68 | 0.49 | 1.65 | 1.50 | 0.74 | 9,985 |
| 1,000,000 | 106.6 | 1.52 | 1.09 | 2.71 | 3.03 | 1.23 | 19,979 |

Peak resident memory of the benchmark process: 2,479 MB.

The Excel report caps each detail sheet at 200,000 rows; the full exception list is always written to `exceptions.csv`.
