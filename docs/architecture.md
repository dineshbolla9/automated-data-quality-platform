# Architecture

```mermaid
flowchart LR
    subgraph Inputs
        F[CSV / TSV / XLSX / Parquet / JSON / JSONL]
        R[YAML ruleset]
        M[Batch manifest]
    end
    subgraph Core["dqp package"]
        IO[io.read_dataset<br/>read as text, SHA-256,<br/>row references]
        P[profiling<br/>types, nulls, distributions,<br/>candidate keys, ruleset draft]
        C[config<br/>Pydantic rule models]
        E[engine.validate<br/>Pandera type checks +<br/>vectorised rules]
        S[score<br/>severity-weighted,<br/>by dimension]
        X[remediation<br/>safe fixes only]
        H[(history<br/>SQLite)]
        G[regression_check]
    end
    subgraph Outputs["reports/&lt;dataset&gt;/&lt;timestamp&gt;_&lt;run_id&gt;/"]
        XL[report.xlsx]
        CSV[exceptions.csv]
        J[summary.json]
        CL[&lt;dataset&gt;_cleaned.csv<br/>cleaning_log.csv]
    end
    F --> IO --> E
    IO --> P
    R --> C --> E --> S
    M --> C
    E --> X --> E
    S --> H --> G
    S --> XL & CSV & J
    X --> CL
    CLI[CLI: dqp] --> Core
    API[FastAPI] --> Core
    UI[Streamlit] --> Core
```

## Design decisions

| Decision | Why |
|---|---|
| Read every column as text first | Type problems become reportable issues with a row reference instead of a crash or a silent `NaN`. Typing is then a rule (`type: date`, `integer`, ...). |
| Pandera for type coercion, plain vectorised pandas for the rest | Pandera's lazy validation gives per-cell failure cases for coercion. Cross-column rules, foreign keys and composite keys are simpler and faster as vectorised pandas expressions, and each one has to produce the same issue shape anyway. |
| Great Expectations / Soda not used | Both are good but heavy for a single-process tool, and their HTML/JSON outputs do not give the Excel exception report with corrective actions that this project targets. The rule model here is small enough to read in one file (`config.py`). |
| YAML rulesets validated by Pydantic (`extra="forbid"`) | Typos in rule files fail loudly at load time, and the same models drive the CLI, API and UI. |
| Polars as an optional reader | Faster CSV parsing on large files (see `performance.md`); the validation engine stays pandas so there is one implementation of each rule. |
| Chunked validation (`--chunk-size`) | csv/tsv/Parquet/jsonl input is streamed chunk by chunk through the same engine; per-row checks are stateless, unique/composite/duplicate-row/foreign-key checks carry a bounded seen-set across chunks, and row-count/scoring aggregate at the end. Results are identical to the whole-frame run (tested). DuckDB spilling of the seen-sets is documented as future work in `docs/chunked_validation.md`. |
| Outputs in a new run folder, `write_dataframe` refuses to overwrite | The original dataset is never modified; every run is reproducible from its SHA-256 fingerprints (source file and ruleset) stored in history. |
| SQLite for history | Zero-configuration, file-based, enough for per-dataset trends and regression checks. |
| Safe fixes only | Automatic remediation is limited to changes that cannot alter meaning (trimming, canonical case of an allowed value, postcode spacing when the result is valid, exact duplicate rows). Everything else stays in the report for a person to decide. |

## Score

For each rule: `pass_rate = 1 − failed / evaluated`. The dataset score is
`100 × Σ(weight × pass_rate) / Σ weight` with weights critical 4, high 3, medium 2, low 1.
Dimension scores use the same formula over the rules of that dimension.
A dataset **passes** when the score is at least the ruleset's `pass_threshold`
**and** no critical rule failed.

Because it is an average of rule pass rates, the score stays high when a few rules fail on a
small share of rows (customers demo: 99.80 with 4.2 % of rows affected). That is why the
report also shows the **clean-row rate** and the gate uses the critical-rule condition.

## Row references

`source_row` is what a person sees when they open the file: for CSV/TSV/XLSX the
spreadsheet row (header = row 1, first data row = 2); for Parquet/JSON the 1-based record
number.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness |
| GET | `/rulesets` | server-side rulesets |
| POST | `/profile` | profile an uploaded file (optional ruleset draft) |
| POST | `/validate` | validate an upload against a server ruleset or an uploaded YAML; optional reference files and cleaned copy |
| GET | `/reports/{run_id}` | download the Excel report |
| GET | `/reports/{run_id}/exceptions.csv` | download exceptions |
| GET | `/reports/{run_id}/cleaned.csv` | download the cleaned copy |
| GET | `/history` | run history (optional `dataset` filter) |

Uploads are size-limited (`DQP_MAX_UPLOAD_MB`), stored under random names, deleted after
the run, and file types, ruleset names and run ids are allow-listed.
