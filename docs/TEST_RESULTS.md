# Test results

Every result below comes from a command run on **2026-12-22** against branch `docs/open-source-launch-kit`. "Baseline" is the branch head before the work in this document (`ccb3748`). "After" is the final head of this branch: commits `0149ba8`, `6d9429b`, `87d3102`, `08e83be`, plus the final commit that adds the Streamlit privacy default, the project URLs and these documents. Nothing here is copied from an earlier report.

**Environment:** macOS arm64 (Darwin 27.2.0), Python 3.13.17, Node 24.22.1, PostgreSQL **16.16** (a throwaway local server; CI uses PostgreSQL 17), clean virtual environments created for this run.

## Python

| Check | Command | Baseline | After |
|---|---|---|---|
| Lint | `ruff check .` | All checks passed | All checks passed |
| Format | `ruff format --check .` | 70 files formatted | 81 files formatted |
| Main test suite | `pytest` (with `DQ_REQUIRE_DATABASE=1` and a PostgreSQL URL, as CI does) | 84 passed, 2 skipped | **101 passed, 2 skipped** |
| Shared package | `cd packages/saas-core && pytest` | 28 passed | not changed |
| Migrations | `alembic upgrade head`, `alembic check`, `alembic downgrade base` | all three ran cleanly ("No new upgrade operations detected") | not changed |
| Synthetic batch | `dqp demo` then `dqp batch rulesets/demo_manifest.yaml --clean` | ran; products PASS, customers and orders FAIL | same |
| Quality gate | `dqp validate ... --fail-on-error` | exit code 2, as designed | exit code 2 |

The 2 skipped tests are the browser tests in `tests/e2e/test_web_flow.py`. They need the Docker stack (`E2E_BASE_URL`) and were **not run locally** (see "Not run").

The 17 added tests are `tests/test_security_exceptions.py` (12), `tests/test_packaging.py` (3) and `tests/test_privacy_defaults.py` (2). The test that checks detection against the injected defects, `test_detects_exactly_the_injected_defects` in `tests/test_engine.py`, passes for all three demo datasets.

I checked that the new packaging test catches the bug it was written for: temporarily deleting `numpy` from `[project].dependencies` made it fail with `imported but not in [project].dependencies: {'numpy': [...]}`, and the file was then restored.

## Dependency security

| Check | Result |
|---|---|
| `pip-audit -r requirements.txt` (no ignore) | 1 finding: `pillow 13.0.0`, CVE-2026-137940, no fix version available |
| `pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940` (as CI runs it) | No known vulnerabilities found, 1 ignored |
| `pip-audit` on `requirements-service.txt` (without editable and `-r` lines, as CI runs it) | No known vulnerabilities found |
| `python scripts/check_security_exceptions.py` | `ok: CVE-2026-137940 still has no patched pillow release (>= 13.1.0) on PyPI` |
| `npm audit --omit=dev --audit-level=high` in `web/` | found 0 vulnerabilities |

Details and the reasoning are in [SECURITY_REVIEW.md](SECURITY_REVIEW.md) and [security-exceptions.md](security-exceptions.md).

## Web application (`web/`)

| Check | Result |
|---|---|
| `npm ci` | succeeded |
| `npm run lint` (ESLint) | no output, exit 0 |
| `npx tsc --noEmit` | exit 0 |
| `npm run build` | succeeded; all listed routes prerendered or dynamic as expected |

## Packaging

| Check | Result |
|---|---|
| `python -m build` | built `dqp-1.0.0-py3-none-any.whl` (about 58 KB) and `dqp-1.0.0.tar.gz` |
| `twine check` | both PASSED |
| Wheel contents | the `dqp` and `dqp/service` packages and licence metadata only; no data files, tests, `.env`, keys or reports |
| Clean install of the **original** wheel | **failed**: the wheel declared no dependencies, so `dqp demo` crashed with `No module named 'numpy'` (fixed in `6d9429b`) |
| Clean install of the **fixed** wheel | succeeded in a fresh virtual environment; `dqp --help`, `dqp demo`, `dqp profile`, `dqp validate` all ran from the installed wheel, outside the source tree |
| Excel report from the installed wheel | opens with `openpyxl`; 10 sheets: Executive Summary, Rule Results, Missing Values, Duplicate Records, Invalid Formats, Schema Violations, Business Rules, All Exceptions, Column Profile, Quality History |

## Documented commands (README)

| Command | Result |
|---|---|
| `dqp profile data/demo/customers.csv --suggest <file>` | exit 0; 34-line draft ruleset written |
| `dqp validate data/demo/customers.csv --ruleset rulesets/customers.yaml --clean` | exit 0 |
| `dqp validate data/demo/orders.csv ... --fail-on-error` | exit 2 (FAIL), as documented |
| `dqp batch rulesets/demo_manifest.yaml` | exit 0 |
| `dqp history --dataset customers` | exit 0 |
| `uvicorn dqp.api:app` then `curl -F file=@data/demo/customers.csv -F ruleset=customers .../validate` | `/docs` returned HTTP 200; `/validate` returned `summary`, `rule_results`, `issues_preview` and report URLs |
| `streamlit run app/streamlit_app.py` | `/_stcore/health` returned `ok`; the capture script drove it through all six tabs |
| `bash scripts/demo.sh` (new) | exit 0; the six steps ran |
| `docker compose config` (after the loopback change) | parses; resolved config shows `host_ip: 127.0.0.1` for ports 8000 and 8501 |

## Repository hygiene

| Check | Result |
|---|---|
| Key-shaped strings (AWS, GitHub, Slack, Google, private-key blocks) in tracked files | none |
| Same patterns across all 46 commits on all branches | none |
| Tracked env or key files | only `.env.example` |
| Tracked files over 1 MB | none |
| Internal links in `*.md`, `*.cff`, `*.yml` | none broken |
| External URLs (12 found) | 11 returned HTTP 200; the 12th is the Docker-network name `http://service-api:8000`, not a public address |

## Not run

- **Docker image build and browser end-to-end tests (`tests/e2e`), locally.** The Docker daemon is not running on this machine and the sandbox could not start it. They were verified on GitHub instead: see the next section.
- **Python 3.11 and 3.12.** `requires-python` is `>=3.11` but everything was tested on 3.13 only.
- **Accessibility and cross-browser testing of the Next.js web app** (axe, Firefox, WebKit). Only Chromium was used, and only for the Streamlit screenshots and recording.
- **The 44 MB real-data download** (`scripts/download_uci_incidents.py`) and the tests marked `real`.
- **`scripts/benchmark.py`.** The figures in `docs/performance.md` were not re-measured. The 200,000-row performance test inside `pytest` did run and pass.
- **Literal `make setup`, `make api`, `make ui`.** I ran the equivalent commands (`pip install -r requirements-dev.txt -e .`, `uvicorn ...`, `streamlit run ...`) in a fresh environment.
- **CI on the commit that adds the final report.** See [FINAL_EXECUTION_REPORT.md](FINAL_EXECUTION_REPORT.md).

## GitHub Actions (independent confirmation)

[CI run #38](https://github.com/dineshbolla9/automated-data-quality-platform/actions/runs/51054097547) on commit `949a70f` (pull request #21), opened and read in the browser on 2026-12-22: **Success, 5m 9s, all four jobs green.**

| Job | Result | Time |
|---|---|---|
| `test` | succeeded; steps include lint, the full test suite, shared package tests, migrations round trip, synthetic batch, **the new "Built wheel installs and runs in a clean environment" step (21 s)**, the quality gate and the dependency audit with the exception guard (14 s) | 2m 32s |
| `web` | succeeded | 31s |
| `docker` | succeeded (image build) | 1m 17s |
| `e2e` | succeeded (PostgreSQL, API, web and mail in Docker, driven by a real browser) | 2m 12s |

I did not open the logs of the `docker`, `e2e` and `web` jobs, only their status in the run graph; the `test` job's step list I read in full.

## Warnings seen

One `StarletteDeprecationWarning` from `fastapi.testclient` ("Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead"). It comes from a test dependency, not from project code, and is already filtered in `pyproject.toml` for the main suite. It will need attention when the dependency drops `httpx` support.

## Branch `hardening/regex-csp-matrix` (local results, before CI)

| Check | Command | Result |
|---|---|---|
| Lint and format | `ruff check .` and `ruff format --check .` | All checks passed; 84 files formatted |
| Main suite | `pytest` with PostgreSQL | **107 passed, 3 skipped** (the 3 are browser tests, which need `E2E_BASE_URL`) |
| Shared package | `cd packages/saas-core && pytest` | **35 passed** (was 28) |
| Web | `npx eslint .`, `npx tsc --noEmit`, `npx next build`, `npm audit` | clean, exit 0, built, 0 vulnerabilities |
| Dependency audit | `pip-audit` as CI runs it | main: no known vulnerabilities, 1 ignored (Pillow, documented); service: none |
| Migrations | `alembic upgrade head` and `alembic check` | no new operations detected |
| Browser e2e (local) | repo's `tests/e2e` against the production standalone build, the real API, PostgreSQL, a local SMTP sink and a MailHog-compatible shim | **3 passed**: CSP header and nonce, signed-out redirect, full sign-up, organisation, sample check and download flow, with the fixture failing on any CSP violation |

Added in this branch: `tests/test_pattern_safety.py` (6), `packages/saas-core/tests/test_mail_failures.py` (6), two CSP tests in `packages/saas-core/tests/test_auth.py`, and CSP checks in `tests/e2e/test_web_flow.py`.

Evidence worth knowing about:

- **CSP**: injected inline `<script>` and `onerror` markup ran with the policy removed and were blocked with it. An earlier "negative control" that created a script through the DOM was invalid (`'strict-dynamic'` trusts scripts created by trusted code) and was replaced by markup injected into the response.
- **Mail failures**: four of the six tests fail against the pre-change code. My first version of these tests injected the failing mailer into the wrong object and passed without exercising the failure; counting send attempts in each test exposed that.
- **Python versions**: CI run #41 showed 3.12 passing install, tests, saas-core tests and a clean wheel install, and **3.11 failing at install**: `numpy==2.5.5` has no 3.11 build (`pip install --dry-run --python-version 3.11` reports the same). The floor is now `>=3.12`. `packages/saas-core/pyproject.toml` still says `>=3.11`; that package was not tested on 3.11 separately.
- **Not verified**: Firefox and WebKit for the Next.js app, the Docker image build for the CSP change (CI `docker` job), screen-reader behaviour, and the CSP under HTTPS with HSTS.
