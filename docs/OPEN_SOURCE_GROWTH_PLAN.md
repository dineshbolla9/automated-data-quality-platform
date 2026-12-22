# Open-source growth plan

The goal is real users and contributors, earned by being useful and easy to try. This plan contains **no** star buying, follow-for-follow, star exchanges, fake accounts, copied activity or community spam. Those are against GitHub's rules, can get an account restricted, and are easy for recruiters and maintainers to spot. Nothing in this document has been published anywhere.

## Where the project stands (facts only)

- No adoption data is claimed anywhere. This review did not look at stars, forks, clones or traffic, and none of that is used below.
- Works from a clean clone: `pip install -r requirements-dev.txt -e .` then `dqp demo` (verified 2026-12-22).
- A reproducible demonstration exists (`scripts/demo.sh`, [DEMO_GUIDE.md](DEMO_GUIDE.md)) with real screenshots.
- Claims you may make, because a test or document backs them:
  - On the bundled synthetic data the engine reports exactly the injected defects (`test_detects_exactly_the_injected_defects`, passing for all three datasets). This is **synthetic data with known answers**, not a claim about real-world accuracy.
  - Timings in `docs/performance.md` (for example 1,000,000 rows: read 1.5 s with pandas, validate 3.0 s). They were measured on an Apple M4 and **not re-measured** in this review. Say "measured on an Apple M4" when quoting them.
- Claims you may **not** make: hosted service, users, production use, an independent security audit, a PyPI package (the `dqp` name is taken; see [RELEASE_READINESS.md](RELEASE_READINESS.md)), or fixes for the Pillow CVE.

## Before any announcement

1. Merge PR #21 after CI is green on its final commit.
2. Resolve the PyPI name question, or keep the install instructions as a source install and say so.
3. Check the repository page as a stranger would: description, topics, website link, README top, a first-run path of fewer than five commands. (Descriptions, topics and the website link were already set earlier; re-check them.)
4. Label three or four small, well-scoped issues `good first issue` with enough detail to start. Candidates from the open findings in [ENGINEERING_AUDIT.md](ENGINEERING_AUDIT.md) and [SECURITY_REVIEW.md](SECURITY_REVIEW.md): an `httpx2` test-client migration (a Starlette deprecation warning in the tests), moving the web app's inline `style` props to CSS classes so `style-src` can drop `'unsafe-inline'`, a Content-Security-Policy for the Streamlit app and the demo API, pinning Docker base images by digest, and a CSP violation-report endpoint. (The CI Python matrix, the web CSP and the rule-regex timeout from the earlier list are done in PR #22.) Write each as a real task you would review, not a placeholder.
5. Turn on GitHub Discussions only if you will answer them; `DISCUSSIONS.md` already exists from PR #21.

## Channels, in order of expected value

| Channel | What to post | Notes |
|---|---|---|
| Your LinkedIn | One post with the demo recording and the repository link | Your own network; approval needed before posting |
| Data-engineering communities you already belong to | A short "what I built and what I learned" write-up, not an advertisement | Read each community's self-promotion rules first; many allow it only on set days or in a dedicated thread |
| A technical write-up (blog or `docs/`) | "How the injected-defect ground truth works" and "Why a 99.9 score can still fail" | Both are true, specific and checkable from the repository |
| Related open-source projects | Useful contributions (docs, issues, small fixes) to the libraries this uses, such as Pandera | Builds a genuine reputation; do not advertise this project in unrelated threads |

## Draft LinkedIn post (not posted; needs your approval and your edits)

> I built an open-source data quality tool and I want honest feedback on it.
>
> It profiles a dataset, validates it against YAML rules, and writes an Excel exception report where every issue points back to a source row. A `--fail-on-error` flag returns exit code 2, so it can gate a pipeline.
>
> How I checked it: the demo data is synthetic, with defects injected at known rows, and a test asserts the engine finds exactly those rows. That is a check against known answers, not a claim about real-world accuracy.
>
> What it is not: there is no hosted version, it has had no independent security audit, and the web product is local only. One dependency vulnerability (a Pillow bug with no patched release yet) is documented in the repo, with a CI check that fails the day a fix ships.
>
> Try it in a few commands: github.com/dineshbolla9/automated-data-quality-platform
>
> If you work with messy data, I would value your view on which rules or reports are missing.

Edit the tone to your own voice. Add the demo video as a native upload. Do not add numbers you have not re-measured.

## Draft community post (not posted)

Title: "Open-source data quality tool with traceable Excel reports: feedback wanted"

Body: two sentences on what it does, one on how it was tested (synthetic data with known defects), one on limits (local only, not audited), then the repository link and one specific question, for example "Which validation rules do you write most often that are missing here?" Check the community's rules before posting; if self-promotion is not allowed, do not post.

## Measuring success honestly

Track these yourself from GitHub's Insights and issues pages; do not guess or round up:

- Unique visitors and clones (Insights, Traffic; only the last 14 days are kept, so note them weekly).
- Issues opened by people other than you, and pull requests from outside contributors.
- Time to first response on issues (aim for 48 hours; say so in `SUPPORT.md` only if you will keep to it).
- Stars are an outcome, not a target. Never quote a number you have not looked at that day.

## Maintenance promises worth making

Only promise what you will do: respond to security reports through `SECURITY.md`, keep CI green, merge or answer pull requests in a stated time, and keep `docs/security-exceptions.md` current. A short, honest "this is maintained by one person" note is better than an implied team.
