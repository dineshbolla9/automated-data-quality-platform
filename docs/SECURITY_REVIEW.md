# Security review

Scope: the repository at `docs/open-source-launch-kit`, reviewed on 2026-12-22 by reading code and configuration and by running the checks listed in [TEST_RESULTS.md](TEST_RESULTS.md). This is **not an independent security audit** and no penetration test was run. Statements marked *read* come from reading code; *ran* means I executed something.

## 1. Pillow CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9): not fixed, documented, now self-expiring

**Status: BLOCKED by an upstream release. The project is not claimed to be free of this vulnerability.**

- *Verified advisory:* the GitHub advisory (published 2026-12-21) lists affected versions `<= 13.0.0`, patched version `13.1.0`, severity low. OSV lists the same range, CVSS v4 `AV:L/AC:H/AT:P/UI:P` with availability impact only. The flaw is a divide/modulo overflow in `ImageMath` that crashes the process on a crafted mode-`I` image. Impact: denial of service.
- *Ran, package index:* PyPI's newest Pillow is `13.0.0`; `pip index versions pillow` agrees; `https://pypi.org/pypi/pillow/13.1.0/json` returns 404. **No patched, installable version exists.** Every older release is also affected, so downgrading does not help.
- *Ran, dependency tree:* Pillow is installed only because `streamlit` requires `pillow<14,>=9.2.0` (`pip show pillow` lists `Required-by: streamlit`). The project imports no `PIL`, and across all `.py` files in the clean environment only Pillow's own `ImageMath.py` mentions `ImageMath`.
- *Exposure assessment:* the crash needs something to call `ImageMath` division or modulo on an attacker-supplied image. Nothing in this project or its installed dependencies does, and the web service takes tabular data, not images. Exposure looks very low, but that is a reading of the code, not a proof.
- *What changed:* the earlier `--ignore-vuln` flag stays (one ID only), but `scripts/check_security_exceptions.py` now fails CI as soon as a Pillow `>= 13.1.0` appears on PyPI, and also fails if CI ignores any ID that is not documented. `tests/test_security_exceptions.py` covers both behaviours offline. See [security-exceptions.md](security-exceptions.md) for the removal steps.
- *Ran, proof the exception hides nothing else:* `pip-audit` without the flag reports exactly one finding (this one); with the flag it reports none, for both requirement files.

## 2. Findings fixed in this review

| Finding | Severity | Fix | Commit |
|---|---|---|---|
| The wheel and sdist declared **no dependencies**. A clean `pip install` of the built package crashed on first use. | Medium (broken release, and an unpinned supply-chain surface for anyone who installed it by hand) | Declared dependencies and `api`/`ui` extras with tested minimums and major-version caps; pinned `numpy` (imported directly, previously unpinned); added tests and a CI wheel smoke test | `6d9429b` |
| The demo API (port 8000, **no authentication, accepts file uploads**) and the Streamlit UI (8501) were published on every network interface by `docker compose up`. | Medium on a shared network | Published on `127.0.0.1` only, as the database, mail and web services already were | `87d3102` |
| Pillow exception could outlive its reason, and other suppressions could be added silently. | Process risk | Guard script and tests (section 1) | `0149ba8` |
| `make ui` and the README's `streamlit run` sent anonymous usage statistics to Streamlit, because Streamlit's default is `gatherUsageStats = true` (`streamlit config show`). Only the Docker command turned it off. | Low (privacy) | `.streamlit/config.toml` sets it to false; `tests/test_privacy_defaults.py` guards it. `streamlit config show` from the repo root now reports `false` | see the commit that follows `08e83be` |

## 3. Reviewed and found sound (read)

- **Uploads (`src/dqp/api.py`):** extension allowlist (415 otherwise); random server-side filenames (`uuid4` plus suffix), so a client filename never becomes a path; streamed size limit returning 413 (`DQP_MAX_UPLOAD_MB`, default 50).
- **Path inputs:** server ruleset names must match a strict pattern before they are joined to a path, and run IDs are validated; tests include `../etc/passwd` and `../../etc`.
- **YAML:** every load uses `yaml.safe_load` (`src/dqp/config.py`).
- **Secrets:** none in the tree or in any of the 46 commits on any branch (pattern scan, *ran*). `.env.example` contains no values; the compose file reads `POSTGRES_PASSWORD` and `APP_SECRET_KEY` from `.env`, and CI generates throwaway values.
- **Containers:** both images run as non-root users (`appuser`, `app`).
- **Accounts (`packages/saas-core`):** Argon2 password hashing, database-backed sessions (so logout revokes them), CSRF defence for cookie sessions, per-IP rate limiting on auth endpoints, `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on API paths, and HSTS when the `cookie_secure` setting is on. Tenant isolation has tests (`test_organisations_are_isolated`, `test_other_tenants_resources_are_invisible`, `test_viewer_permissions`).
- **Retention:** workspaces can set `retention_days`; a background worker deletes expired original uploads hourly and marks them deleted (`purge_expired_originals`).

## 4. Open findings and limitations

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | No `Content-Security-Policy` header on the API or the web app. | Low to medium | **Mitigated** (branch `hardening/regex-csp-matrix`). Web app: per-request nonce CSP from `web/src/proxy.ts` (`script-src 'self' 'nonce-…' 'strict-dynamic'`, `connect-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri`/`form-action` `'self'`); every page renders per request so the nonce can be applied. Service API: `default-src 'none'; frame-ancestors 'none'` on everything except the development-only `/api/docs`. **Verified in Chromium** against the production standalone build and the real API: no violations across `/`, `/login`, `/register`, `/forgot-password` and the full sign-up, organisation, sample check and download flow; injected inline `<script>` and `onerror` markup run without the CSP and are blocked with it. **Known weaknesses:** `style-src` keeps `'unsafe-inline'` because pages use React inline `style` props; the policy is enforced, not report-only, with no violation reporting endpoint; the demo API (`dqp.api`) and Streamlit app have no CSP. |
| 2 | Rate limiting is **per process** (documented in the README). With several API workers the effective limit multiplies. | Low | Documented limitation. |
| 3 | The unauthenticated demo API accepts uploads of up to 50 MB and runs validation on them; no per-client throttling. | Low (now loopback only) | Do not expose it to a network without a reverse proxy and authentication. |
| 4 | Uploaded YAML rulesets may contain regular expressions; a pathological pattern could hang validation (ReDoS). | Low | **Mitigated** (branch `hardening/regex-csp-matrix`): patterns must compile and be at most 500 characters at load time; matching uses the `regex` package with a 0.5 s per-value timeout and a per-rule budget of 10 s plus 50 µs per value. Tested with `(a|aa)+$`. The limits bound the damage per rule; they do not make a hostile ruleset safe to accept from anonymous users, and the demo API is still unauthenticated. |
| 5 | Docker base images are referenced by tag (`python:3.13-slim`, `node:26-alpine`, `postgres:17-alpine`), not by digest. | Low | Open. Dependabot proposes bumps. |
| 6 | The project has had no independent audit; the README says so. | n/a | Keep this wording. |
| 7 | I did not review: the database models and migration SQL line by line, the Next.js client code, e-mail template content, or the behaviour of the stack under the Docker e2e tests. | n/a | Not reviewed. |
| 8 | **Found while testing:** a mail-server outage made forgot-password return a 500 only for registered addresses (an account-enumeration side channel), made sign-up return 500 after creating the account (a retry then said the address already exists), and returned 500 for a saved invitation. | Low to medium (needs a mail outage) | **Fixed** (branch `hardening/regex-csp-matrix`). Delivery failures are now a typed `EmailDeliveryError` (logged without recipient or content). Forgot-password and resend answer identically for known and unknown addresses. Sign-up succeeds and the response carries `X-Email-Delivery: failed`, so the page says plainly that nothing was sent instead of claiming it was; the account can request a new link. Invitations return 502 with an explanation (the invitation is kept). Six tests, four of which fail against the old code (checked by restoring it). Verified in a real browser with the mail server down and up. |

## 5. Privacy

The platform stores uploaded files, validation results and account data (e-mail, organisation, role) only in the deployment that runs it. Nothing in the repository sends data to a third party. The demo uses synthetic data only. The web product is **not hosted anywhere**; whoever deploys it is the data controller and must set their own retention and privacy notices. A search of `app/`, `src/`, `web/src/`, `web/public/` and `web/next.config.ts` for common analytics and error-tracking libraries (Google Analytics, Segment, PostHog, Sentry, Mixpanel, Plausible, Hotjar, Amplitude, Datadog and similar) found none. The only external addresses in the code are GitHub links, the UCI dataset page and a DOI. That search covered source files, not the compiled Next.js bundle or `node_modules`. Streamlit's own usage statistics were on by default until the fix in section 2.
