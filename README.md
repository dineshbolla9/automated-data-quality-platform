# Automated Data Quality Platform

A reusable data quality tool for tabular data: it profiles a dataset, validates it against
a YAML ruleset, scores it, writes an Excel exception report that a business user can work
through row by row, and keeps a history of scores so regressions are caught between runs.
It runs from the command line, a REST API or a Streamlit interface.

![Quality summary](docs/screenshots/01_quality_summary.png)

## The problem

Data problems usually surface late: a dashboard shows the wrong total, a load job fails,
or a customer receives a letter at an invalid address. Checks are often one-off scripts
that report "37 rows failed" without saying which rows, why, or what to do about them,
and nothing records whether quality is getting better or worse.

This platform makes the checks declarative and repeatable:

- **Rules live in YAML**, not code, so an analyst can read and change them.
- **Every exception points to a source row** (the row number you see in Excel), with the
  offending value, severity and a suggested corrective action.
- **Each run is fingerprinted** (SHA-256 of the data file and the ruleset) and stored in a
  history database, and the run is compared with the previous one.
- **The original file is never modified.** Optional safe fixes are written to a separate
  cleaned copy with a change log, and the cleaned copy is re-validated to show before and after.

## Features

| Area | What is implemented |
|---|---|
| Profiling | inferred type and type conformity, nulls, distinct and uniqueness, top values, category lists, character patterns, numeric statistics with IQR outliers, date ranges, candidate keys, duplicate rows, and a draft ruleset (`dqp profile --suggest`) |
| Validation | declared schema (missing/extra columns), types via Pandera, required, unique, allowed values (with case/whitespace variant detection), email / UK postcode / phone / URL / UUID formats, regex patterns, length, numeric and date ranges, future dates, composite primary keys, duplicate business keys, cross-column business rules, conditional required fields, referential integrity across datasets, row-count bounds; optional chunked mode (`--chunk-size`) validates csv/tsv/Parquet/jsonl files larger than memory with identical results (see [docs/chunked_validation.md](docs/chunked_validation.md)) |
| Scoring | severity-weighted score (0–100), scores per quality dimension (completeness, uniqueness, validity, consistency, integrity), clean-row rate, PASS/FAIL gate |
| Reporting | Excel report with 12 sheets, `exceptions.csv`, `summary.json` |
| Automation | CLI, batch manifests, structured JSON logging, exit code 2 for a failed quality gate (for CI pipelines), FastAPI upload endpoints, Streamlit UI |
| Observability | SQLite run history, per-rule results over time, regression check (score drop, newly failing rules, more failures than last run) |
| Remediation | safe fixes only (trim, canonical category case, lower-case email, postcode spacing, exact duplicate rows), with a change log and re-validation |

## Architecture

```mermaid
flowchart LR
    F[CSV / XLSX / Parquet / JSON] --> IO[read as text<br/>+ SHA-256]
    R[YAML ruleset] --> C[Pydantic config]
    IO --> P[profiling]
    IO --> E[validation engine<br/>Pandera + vectorised rules]
    C --> E --> S[scoring]
    E --> X[safe fixes] --> E
    S --> O[report.xlsx<br/>exceptions.csv<br/>summary.json]
    S --> H[(SQLite history)] --> G[regression check]
    CLI & API[FastAPI] & UI[Streamlit] --> E
```

Design decisions, the scoring formula and the API are described in
[docs/architecture.md](docs/architecture.md). The full rule syntax is in
[docs/rules_reference.md](docs/rules_reference.md).

## Technology

| Technology | Used for |
|---|---|
| Python 3.13, pandas 3 | validation engine (vectorised checks) |
| Polars | optional faster CSV reader for large files (`--engine polars`) |
| Pandera | type coercion with per-cell failure cases |
| Pydantic | ruleset models; invalid rule files fail at load time |
| XlsxWriter / openpyxl | writing the Excel report / reading Excel input and verifying reports in tests |
| SQLite | quality history |
| FastAPI, Streamlit, Plotly | API and user interface |
| pytest, Ruff, pip-audit, GitHub Actions, Docker | testing and delivery |

Great Expectations and Soda Core were considered. They are capable frameworks, but this
project needed row-level exception reports with corrective actions in Excel, which those
tools do not produce directly, so a small rule engine on top of Pandera was simpler.

## Quick start

Requires Python 3.11+ (tested with 3.13).

```bash
git clone https://github.com/dineshbolla9/automated-data-quality-platform.git
cd automated-data-quality-platform
make setup            # creates .venv and installs the package with dev tools
make demo             # generates synthetic data and validates it as a batch
```

Without `make`:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt -e .
dqp demo
dqp batch rulesets/demo_manifest.yaml --clean
```

Reports are written to `reports/<dataset>/<timestamp>_<run_id>/`.

### Command line

```bash
dqp profile data/demo/customers.csv --suggest drafts/customers.yaml   # profile + draft ruleset
dqp validate data/demo/customers.csv --ruleset rulesets/customers.yaml --clean
dqp validate data/big.csv --ruleset rulesets/big.yaml --chunk-size 50000   # stream a file larger than memory
dqp validate data/demo/orders.csv --ruleset rulesets/orders.yaml \
    --ref customers=data/demo/customers.csv --ref products=data/demo/products.csv \
    --fail-on-error                                                    # exit code 2 on FAIL
dqp batch rulesets/demo_manifest.yaml
dqp history --dataset customers
```

### API and user interface

```bash
make api    # http://localhost:8000/docs
make ui     # http://localhost:8501
```

```bash
curl -F file=@data/demo/customers.csv -F ruleset=customers http://localhost:8000/validate
```

### Docker

```bash
docker compose up --build    # API on :8000, UI on :8501, demo data generated in the image
```

### Real public data (optional)

```bash
python scripts/download_uci_incidents.py   # 44 MB, checksum verified, saved to data/real/
dqp validate data/real/incident_event_log.csv --ruleset rulesets/uci_incident_events.yaml
```

## Web product (multi-tenant, runs locally)

A web application on the same validation engine, for teams: accounts with e-mail verification, organisations with roles, one
workspace per dataset, versioned rulesets, background checks, run history, downloadable reports and an audit log. Uploaded
originals are kept read-only and are never modified.

```bash
cp .env.example .env   # then set POSTGRES_PASSWORD and APP_SECRET_KEY (openssl rand -hex 32)
docker compose --profile service up -d --build db mail service-api service-web
```

Open http://localhost:3200, create an account, and confirm it from the local mail inbox at http://localhost:8027.
**Create sample workspace** then checks a synthetic customer file with injected problems.

```mermaid
flowchart LR
  B[Browser] --> W[Next.js web app]
  W -->|"/api proxy, HttpOnly cookie"| A[FastAPI service]
  A --> P[(PostgreSQL: accounts, rules, runs, audit)]
  A --> F[(Tenant files: read-only originals, reports)]
  A --> K[Background worker] --> E[Validation engine]
  A --> M[SMTP / MailHog]
```

![Checks in the web app](docs/screenshots/web_checks.png)
![Issues traced to source rows](docs/screenshots/web_issues.png)

**Status:** tested locally (API tests on PostgreSQL and a browser test in CI). It is **not hosted anywhere**, has no billing,
has not had an independent security audit, and rate limiting is per process. It is not ready to expose to the internet as is.

## Results

All figures below come from runs in this repository on a MacBook (Apple M4, 16 GB).

### Synthetic demo data with known defects

`dqp demo` generates three related datasets (5,008 customers, 120 products, 20,000 orders)
with a fixed seed and injects defects into known rows. The injected rows are written to
`ground_truth.json`, and a test compares them with what the engine reports.

- **All 18 injected defect types were detected with 100 % precision and recall** (every
  injected row reported, no other row reported for those rules).

| Dataset | Rows | Score | Clean rows | Issues | Status | After safe fixes |
|---|---:|---:|---:|---:|---|---|
| customers | 5,008 | 99.80 | 95.8 % | 218 (20 critical, 95 high, 103 medium) | FAIL | 99.82, 22 changes |
| products | 120 | 100.00 | 100 % | 0 | PASS | – |
| orders | 20,000 | 99.94 | 99.2 % | 158 (50 critical, 40 high, 68 medium) | FAIL | 99.94, 25 changes |

Both failures come from critical rules (duplicate customer ids, orders referencing
customers that do not exist), which fail the dataset regardless of the score.
The whole batch runs in about 1.5 seconds.

Note that the score stays near 100 even though 4.2 % of customer rows have at least one
issue: it is an average of rule pass rates. For that reason the clean-row rate and the
critical-rule gate are reported next to it.

### Real data: UCI incident management event log

The [UCI "Incident management process enriched event log"](https://archive.ics.uci.edu/dataset/498)
(141,712 events from a ServiceNow instance) was validated with
`rulesets/uci_incident_events.yaml`:

| Rule | Failed rows |
|---|---:|
| `resolution_fields` (resolved incidents must have `resolved_at`) | 3,119 |
| `closed_code.required` | 219 |
| `category.required` | 78 |
| `caller_id.required` | 29 |
| `incident_state.allowed_values` (state `-100`) | 5 |
| `updated_after_opened` | 5 |
| `event_key` (number + sys_mod_count unique) | 0 |

Score 99.89, PASS, 3,455 issues, about 12 seconds including the Excel report.
These findings shaped the cleaning rules in the companion project
[it-service-intelligence-platform](https://github.com/dineshbolla9/it-service-intelligence-platform).

### Performance

Synthetic customer files, about 1 % invalid emails and 1 % unexpected categories
(`scripts/benchmark.py`, full table in [docs/performance.md](docs/performance.md)):

| Rows | File (MB) | Read pandas (s) | Read polars (s) | Profile (s) | Validate (s) | Excel report (s) |
|---:|---:|---:|---:|---:|---:|---:|
| 100,000 | 10.6 | 0.14 | 0.16 | 0.91 | 0.30 | 0.15 |
| 500,000 | 53.3 | 0.68 | 0.49 | 1.65 | 1.50 | 0.74 |
| 1,000,000 | 106.6 | 1.52 | 1.09 | 2.71 | 3.03 | 1.23 |

Peak memory for the 1 M-row run was about 2.5 GB, because the whole file is held in memory
as text. Larger files can use chunked validation (`--chunk-size`), which streams the input
and produces identical results (see limitations and `docs/chunked_validation.md`).

## Excel report

| Sheet | Contents |
|---|---|
| Executive Summary | score, PASS/FAIL, clean-row rate, dimension scores, issues by severity and category, top failing rules, regression alerts, file fingerprints |
| Rule Results | every rule with evaluated / failed counts, pass rate, severity and status |
| Missing Values, Duplicate Records, Invalid Formats, Schema Violations, Business Rules | exceptions by category: source row, column, value, severity, rule, problem, suggested corrective action |
| All Exceptions | every issue in one filterable table |
| Column Profile | profiling statistics per column |
| Cleaning Log, Before vs After | safe fixes applied and failures per rule before and after |
| Quality History | previous runs of the same dataset, with a line chart |

Exception sheets are capped at 200,000 rows. The full list is always in `exceptions.csv`.

## Screenshots

| | |
|---|---|
| ![Issues](docs/screenshots/02_issues.png) | ![Rule results](docs/screenshots/03_rule_results.png) |
| ![Profile](docs/screenshots/04_profile.png) | ![Before vs after](docs/screenshots/05_before_after.png) |
| ![History](docs/screenshots/06_history.png) | ![API docs](docs/screenshots/07_api_docs.png) |

Screenshots were taken from the running app with `scripts/capture_screenshots.py`.

## Tests

```bash
make test                 # or: pytest
pytest -m "not slow"      # skip the 200k-row performance test
```

76 tests: configuration validation, every check type, ground-truth precision and recall,
chunked validation equivalence with the whole-frame run (cross-chunk duplicates, streaming
foreign-key keys, Parquet/jsonl readers, pipeline and CLI),
null and empty-file edge cases, report outputs (including spreadsheet formula injection),
the safe-fix before/after comparison, the guarantee that inputs are never overwritten,
history and regression checks, API endpoints (including upload limits and path validation),
the Streamlit app (AppTest), a 200,000-row file and the real UCI dataset (skipped if not
downloaded). Web service tests need PostgreSQL and are skipped with a message without it.
CI runs lint, tests, migrations, pip-audit, npm audit, Docker builds and the browser tests
against the running stack.

## Project layout

```
src/dqp/        config, io, profiling, engine, remediation, history, report_excel, pipeline, cli, api
app/            Streamlit interface
rulesets/       example rulesets and batch manifest
scripts/        benchmark, real-data download, screenshot capture
tests/          unit, integration, interface and performance tests
docs/           architecture, rule reference, performance results, screenshots
```

## Limitations and next steps

- Profiling the whole file, safe-fix remediation and the Excel report still work in memory
  (the exception list itself is materialised). Validation itself has a chunked mode
  (`--chunk-size`, csv/tsv/Parquet/jsonl) that streams files larger than memory; see
  [docs/chunked_validation.md](docs/chunked_validation.md) for its memory bounds. xlsx and
  json-array inputs are not chunkable and use the in-memory reader.
- Rules apply within a dataset or between datasets by key. There is no statistical drift
  detection (for example distribution shifts between runs) beyond rule pass rates.
- In the command-line and Streamlit tool, history is a local SQLite file; the web product stores it in PostgreSQL.
- The single-user API (`dqp.api`) has no authentication and is intended for local or trusted-network use. Use the web
  product when accounts and permissions are needed.
- The UK postcode and phone formats are pragmatic regular expressions, not full validation
  against reference data.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), the [roadmap](ROADMAP.md) and the [security policy](SECURITY.md).

## Data and licence

Code: MIT, see [LICENSE](LICENSE). Data terms: [DATA_LICENSE.md](DATA_LICENSE.md).
The demo data is synthetic and generated by the code in this repository.
The optional real dataset is the UCI "Incident management process enriched event log"
by C. A. L. Amaral, M. Fantinato and S. M. Peres, licensed CC BY 4.0
([doi:10.24432/C57S4H](https://doi.org/10.24432/C57S4H)). It is downloaded on demand and not
included in this repository.

Author and maintainer: Dinesh Bolla ([@dineshbolla9](https://github.com/dineshbolla9)).
