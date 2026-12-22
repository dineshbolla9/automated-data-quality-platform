# Demo guide

Everything here runs on your machine with **synthetic data only**. Nothing is uploaded anywhere and no account or network access is needed after installation. The demo data is generated with a fixed seed, and the rows where defects were injected are recorded in `data/demo/ground_truth.json`, so the results can be checked rather than taken on trust.

## Reproduce it

```bash
git clone https://github.com/dineshbolla9/automated-data-quality-platform.git
cd automated-data-quality-platform
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt -e .
bash scripts/demo.sh
```

`scripts/demo.sh` runs the six command-line steps below and exits 0. On 2026-12-22 it produced the output quoted here.

## Walkthrough

| Step | What to show | Command | What you should see |
|---|---|---|---|
| 1. Install | A clean environment | the four lines above | the `dqp` command is available (`dqp --help` lists `profile, validate, batch, history, demo`) |
| 2. Load synthetic data | Three related datasets with defects injected | `dqp demo` | `synthetic demo data written to data/demo (376 injected defect rows; see ground_truth.json)` |
| 3. Profile a dataset | Types, missing values, duplicates, and a draft ruleset | `dqp profile data/demo/customers.csv --suggest drafts/customers.yaml` | a JSON profile (`rows`, `columns`, ...) and a draft YAML ruleset that you are told to review |
| 4. Run YAML rules | Validation against `rulesets/customers.yaml` | `dqp validate data/demo/customers.csv --ruleset rulesets/customers.yaml --clean` | `customers score= 99.80 FAIL rows=5,008 issues=218 ...` and a report path |
| 5. Detect defects | Defects found match the injected ones | `pytest tests/test_engine.py -k injected` | 3 passed (one per dataset): the engine reports exactly the injected rows |
| 6. Excel exception report | Traceable issues, one sheet per category | open `reports/customers/<timestamp>_<run_id>/report.xlsx` | 10 sheets: Executive Summary, Rule Results, Missing Values, Duplicate Records, Invalid Formats, Schema Violations, Business Rules, All Exceptions, Column Profile, Quality History |
| 7. Quality score and gate | Score plus a hard fail on critical rules | `dqp validate data/demo/orders.csv --ruleset rulesets/orders.yaml --ref customers=data/demo/customers.csv --ref products=data/demo/products.csv --fail-on-error; echo $?` | `orders score= 99.94 FAIL ...` then `2` |
| 8. Quality history | Scores across runs | `dqp history --dataset customers` | one row per run: time, run id, rows, score, issues |
| 9. Web interface | The Streamlit UI | `streamlit run app/streamlit_app.py` then click **Run validation** | tabs: Quality summary, Issues, Rule results, Profile, Before vs after, History |

### Why a 99.94 score can still say FAIL

The score is a severity-weighted mean of rule pass rates, and the dataset fails if the score is below the threshold (98.0) **or any critical rule fails**. The orders data has 50 critical issues, so it fails even at 99.94. The gate is deliberately strict; this is described on the UI's summary tab.

### What the UI shows (from a real run)

Customers, 5,008 rows: quality score 99.80, status FAIL, 218 issues, 95.8 % of rows with no issues. "Before vs after" applies only unambiguous fixes (trim, case standardisation, postcode spacing, exact duplicates): 22 changes moved the score from 99.80 to 99.82, and everything else is left for a human, as the page states.

## Screenshots

Real captures of the running application are committed in `docs/screenshots/`:

| File | Shows |
|---|---|
| `01_quality_summary.png` | score, status, dimensions and categories |
| `02_issues.png` | issues traced to source rows |
| `03_rule_results.png` | per-rule pass and fail counts |
| `04_profile.png` | column profile |
| `05_before_after.png` | effect of the safe automatic fixes |
| `06_history.png` | score history across runs |
| `07_api_docs.png` | the FastAPI interactive docs |
| `web_checks.png`, `web_issues.png` | the multi-tenant web product |

To regenerate them: start the UI on port 8502 and the API on port 8000, then run `python scripts/capture_screenshots.py` (instructions are at the top of the script). I re-ran it on 2026-12-22: the images match the committed ones apart from run identifiers and history rows, so the committed set was kept.

## Demo recording

`scripts/record_demo.py` drives the real UI in a headless Chromium browser and records a video of it:

```bash
streamlit run app/streamlit_app.py --server.port 8502 --server.headless true     # terminal 1
python scripts/record_demo.py --out demo-recording                               # terminal 2
```

On 2026-12-22 this produced a 27.8-second, 1280 x 800 `.webm` (about 2.4 MB) that clicks **Run validation** and walks through all six tabs. I viewed frames from it to confirm that it shows the quality summary and the before/after view with real values. It is **not committed**: recordings are build output, and a binary of that size is not source. It has no narration.

## What this demo does not show

- The multi-tenant web product: it needs Docker (PostgreSQL, API, web, mail), which could not run on the machine used for this review. Its screenshots in `docs/screenshots/` were committed earlier, and the README says it is not hosted.
- Real data: the optional UCI incident dataset (44 MB download) was not used here.
- Anything running on a server. There is no hosted instance of any part of this project.
