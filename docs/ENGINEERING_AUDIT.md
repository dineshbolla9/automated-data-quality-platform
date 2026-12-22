# Engineering audit

Reviewed on 2026-12-22 on branch `docs/open-source-launch-kit`. The aim was to find real defects, fix those that were provable and small, and record the rest honestly. I did **not** rewrite working code for style.

## What the project is (from the code)

One validation engine (`src/dqp`) behind four front doors:

| Interface | Entry point | Notes |
|---|---|---|
| CLI | `dqp profile / validate / batch / history / demo` | `--fail-on-error` returns exit code 2 on FAIL, so it works as a CI quality gate |
| Single-tenant API | `dqp.api:app` (FastAPI) | file upload, server or uploaded rulesets, report downloads |
| Streamlit UI | `app/streamlit_app.py` | six tabs: summary, issues, rule results, profile, before/after, history |
| Multi-tenant web product | `dqp.service` + `packages/saas-core` + `web/` (Next.js) | accounts, organisations, roles, workspaces, versioned rulesets, background worker, audit log; PostgreSQL; **not hosted anywhere** |

Supporting pieces: YAML rulesets (`rulesets/`), an Excel report writer, a SQLite quality history, synthetic data with a ground-truth file, Alembic migrations, Docker Compose, and a CI workflow with `test`, `web`, `docker` and `e2e` jobs.

## Baseline state (before changes)

PR #21 head `ccb3748` had green CI (4 checks) on GitHub, but only because `pip-audit` was told to ignore the Pillow CVE. Locally every step reproduced green: lint, 84 tests, 28 package tests, migrations round trip, batch, quality gate, web lint/type-check/build, `npm audit`. See [TEST_RESULTS.md](TEST_RESULTS.md).

## Findings

| # | Area | Finding | Evidence | Outcome |
|---|---|---|---|---|
| 1 | Packaging | Built wheel and sdist declared no dependencies; a clean install failed on first run | `pip install` of the wheel in a fresh venv, then `dqp demo`: `No module named 'numpy'` | **Fixed** (`6d9429b`) with declared dependencies, extras, a test and a CI step |
| 2 | Dependencies | `numpy` imported in three modules but not pinned in `requirements.txt` | AST scan of `src/dqp`; the packaging test failed until it was pinned | **Fixed** (`6d9429b`), pinned at the already-installed 2.5.5 |
| 3 | Security | Pillow CVE exception with no expiry and no allowlist | see [SECURITY_REVIEW.md](SECURITY_REVIEW.md) | **Mitigated, not resolved**: no patched release exists (`0149ba8`) |
| 4 | Docker | Unauthenticated demo API and UI published on all interfaces | `docker-compose.yml` | **Fixed** (`87d3102`), loopback only |
| 5 | Tooling | `make audit` ran `pip-audit` without the documented exception, so it failed locally while CI passed | Makefile vs `ci.yml` | **Fixed** (`0149ba8`), now the same command as CI |
| 6 | Support policy | `requires-python = ">=3.11"` but only Python 3.13 is tested anywhere | `ci.yml`, README ("tested with 3.13") | **Fixed.** The new `python-compat` CI job showed that 3.11 cannot install the pinned set (NumPy 2.5.5 has no 3.11 build), while 3.12 passes install, tests and a clean wheel install. `requires-python` is now `>=3.12`; see `docs/DECISIONS.md` |
| 7 | Security | No `Content-Security-Policy` header | `web/next.config.ts`, `saas_core/core.py` | **Mitigated for the web app and service API**, see the security review |
| 8 | Quality | One test-dependency deprecation warning (`httpx` with Starlette's test client) | pytest output | **Open**, cosmetic, comes from a dependency |
| 9 | Process | Open PR #16 ("Add an iban column format") appears to duplicate PR #12, which is already in `main` (`fb7bb95`) | `git log origin/main --grep=iban`, PR list | **Open, not investigated.** Check before merging or closing it |
| 11 | Privacy | `make ui` and the README's `streamlit run` sent Streamlit usage statistics (Streamlit's default is on) | `streamlit config show` before and after | **Fixed**, `.streamlit/config.toml` plus `tests/test_privacy_defaults.py` |
| 12 | Release | The PyPI name `dqp` belongs to an unrelated project | `https://pypi.org/pypi/dqp/json` returned 200 (msgpack cache library); `automated-data-quality-platform` returned 404 | **Open, needs your decision.** See [RELEASE_READINESS.md](RELEASE_READINESS.md) |
| 13 | Metadata | Package metadata had no project URLs | built wheel `METADATA` | **Fixed**: Repository, Issues and Security URLs added (all return 200) |
| 10 | Repository | Stale Dependabot branches remain for PRs already squash-merged (#5, #7), and they conflict with this branch's `ci.yml` | `git merge-tree` | **No action**: they are not open PRs and their changes are already in `main` |

## Areas in the original brief, and what I actually did

| Area | Status |
|---|---|
| Data profiling, validation, rulesets | Exercised through every documented command and the 200,000-row test; `test_detects_exactly_the_injected_defects` passes on all three datasets. Algorithms not re-reviewed line by line |
| Error handling and logging | JSON logging observed (`{"level": "ERROR", ...}` when the broken wheel failed). Not audited further |
| CLI usability | All five commands run; exit codes behave as documented |
| FastAPI endpoints | `/docs` 200, `/validate` returns the documented structure; upload and path handling read and found sound |
| Streamlit | Ran and driven through all tabs by a real browser; screenshots and a recording produced |
| Multi-tenant app, auth, tenant isolation | Code read at a high level and tests run (28 + service tests pass, including isolation and rate limiting). **Not penetration tested** |
| Database models and migrations | Round trip passes on PostgreSQL 16; `alembic check` reports no drift. Models not reviewed line by line |
| Data retention and privacy | Retention purge exists and is documented in code; privacy notes in the security review |
| Docker and Compose | Static review here (the daemon was not running); the CI `docker` job built the image and the `e2e` job ran the full stack in Docker on `949a70f`, both succeeded (run #38). I did not read those job logs |
| Frontend accessibility and responsiveness | **Not audited.** No axe run, no keyboard or screen-reader test, no responsive test of the Next.js app |
| Performance and resource usage | `docs/performance.md` figures exist (Apple M4) but were **not re-measured**; the in-suite 200,000-row test passed |

## Recommendations, in order

1. Watch CI on this branch, then merge #21 only when all four jobs are green.
2. When Pillow 13.1.0 is released, follow [security-exceptions.md](security-exceptions.md); the guard will fail CI to remind you.
3. ~~Decide the Python support floor and add a CI matrix.~~ Matrix added; floor raised to 3.12 on its evidence.
4. ~~Add a `Content-Security-Policy` with the e2e job as the safety net.~~ Done for the web app and service API; the e2e fixture now fails on any CSP violation.
5. Run an accessibility pass (axe plus keyboard) on the Next.js web app and record the results.
6. Resolve PR #16 against #12 and delete the stale merged Dependabot branches.
