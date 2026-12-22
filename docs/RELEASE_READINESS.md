# Release readiness

Assessed on 2026-12-22. **Nothing has been published.** No PyPI upload, no GitHub release, no tag, no hosted deployment. Those need your explicit approval and, for PyPI, a decision on the name below.

## Verdict

Ready to merge as a source release. **Not ready to publish to PyPI as `dqp`** because that name belongs to someone else.

## Blockers and decisions

| # | Item | Status |
|---|---|---|
| 1 | **PyPI name collision.** `https://pypi.org/pypi/dqp/json` returns 200: `dqp` is an unrelated project ("Cache iterator values to disk using msgpack", version 0.1.1, by another author). Uploading would fail, and `pip install dqp` installs the wrong software today. `automated-data-quality-platform` returned 404 (free) on 2026-12-22; availability can change. | **Needs your decision.** Renaming only the distribution (`[project].name`) is enough: the import package and the `dqp` command can stay. The README does not tell anyone to `pip install dqp`, so nothing documented is wrong today |
| 2 | Pillow CVE-2026-137940 has no patched release | **Blocked upstream.** Documented and guarded; see [security-exceptions.md](security-exceptions.md) |
| 3 | CI on the final commit | Observed green on `949a70f` ([run #38](https://github.com/dineshbolla9/automated-data-quality-platform/actions/runs/51054097547): `test`, `web`, `docker`, `e2e` all succeeded). Re-check on whatever commit you actually merge |
| 4 | Python support: `>=3.11` is declared, only 3.13 is tested | Fixed: floor raised to 3.12 after CI showed 3.11 cannot install the pinned NumPy. 3.12 passes in CI |
| 5 | Version number. The package says `1.0.0`; this branch changes packaging behaviour | Your call. A patch release (`1.0.1`) fits the changes below |

## Checklist

| Item | Result |
|---|---|
| Builds (`python -m build`) | Yes: wheel about 58 KB and sdist about 65 KB |
| `twine check` | PASSED for both |
| Declared dependencies (after fix) | Yes; see `pyproject.toml`; guarded by `tests/test_packaging.py` |
| Installs from the wheel into a clean environment and runs | Yes (fixed version) |
| Licence | MIT (`LICENSE`, `License-Expression: MIT` in metadata); data terms in `DATA_LICENSE.md` |
| Project URLs in metadata | Repository, Issues, Security; all three return HTTP 200 |
| `CITATION.cff` | Valid against schema 1.2.0 (`cffconvert --validate`) |
| Community files | `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `SUPPORT.md`, issue templates (`bug_report`, `feature_request`, `config`), pull request template, `ROADMAP.md` |
| Secrets or personal data committed | None found (all 46 commits, all branches). The only personal address is the maintainer contact in `CODE_OF_CONDUCT.md` |
| Large files | None over 1 MB tracked |
| Broken internal links | None |
| External links | 11 of 12 return 200; the 12th is a Docker-network hostname |
| Badges | Only CI and MIT badges are in the README (PR #20). They link to this repository's workflow and licence; no coverage, downloads or version badges that could not be backed |
| Misleading claims | The README states the web product is **not hosted**, has **no independent audit**, and has **per-process rate limiting**. Kept as is |
| Changelog | **None exists.** Draft notes below; add `CHANGELOG.md` when you pick a version |
| Source attribution | `saas-core` is noted as copied from `it-service-intelligence-platform` (MIT). The UCI incident dataset is cited with its DOI and downloaded on demand with a checksum, not committed |

## Draft release notes (unreleased)

**Fixes**
- The built package now declares its dependencies, so `pip install` of the wheel works on its own. Previously a clean install crashed with `No module named 'numpy'`. Optional extras: `dqp[api]` for the single-tenant API, `dqp[ui]` for the Streamlit app.
- `numpy` is now pinned in `requirements.txt` (it is imported directly).
- `docker compose up` now publishes the demo API (8000) and UI (8501) on `127.0.0.1` only. The demo API has no authentication.
- Streamlit usage statistics are off by default when the app is started from the repository root (`.streamlit/config.toml`).
- `make audit` runs the same checks as CI.

**Security and CI**
- One documented exception remains: Pillow CVE-2026-137940, for which no patched release exists. CI now fails when a patched release appears and when any other vulnerability ID is ignored.
- CI builds the wheel and installs it into a clean environment on every run.

**Documentation**
- Engineering audit, security review, test results, release readiness, demo guide and growth plan under `docs/`.
- Reproducible demo scripts: `scripts/demo.sh` (CLI) and `scripts/record_demo.py` (UI recording).
- Project URLs added to the package metadata.

## Before publishing (when you decide to)

1. Decide the distribution name (blocker 1) and update `[project].name`, `CITATION.cff` if needed, and the README install line.
2. Decide the version; update `pyproject.toml`, `CITATION.cff` and add `CHANGELOG.md`.
3. Merge #21 only when all four CI jobs are green on the final commit.
4. Create a PyPI account and a project-scoped API token (or trusted publishing) yourself; never paste tokens into the repository.
5. `python -m build`, `twine check`, then upload to **TestPyPI first** and install from there into a clean environment.
6. Tag the release (`git tag -s vX.Y.Z`), then publish to PyPI and create the GitHub release.

Rollback: PyPI does not allow replacing a file. If a bad release goes out, yank it (`pip` skips yanked versions) and publish a fixed version.
