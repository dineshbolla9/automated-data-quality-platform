# Temporary security exceptions

Each exception here is a known, unfixed vulnerability that CI is told to ignore. None of them is a claim that the dependency is fixed. `scripts/check_security_exceptions.py` runs in CI next to the audit: it fails when a patched release appears on PyPI, and it fails if CI ignores any ID that is not listed here.

## CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9): Pillow `ImageMath` divide/modulo crash

- **Status:** open and unfixed upstream. Checked on 2026-12-22.
- **Advisory:** [GHSA-rr9w-vmjp-9cg9](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9), published 2026-12-21. Affected: Pillow `<= 13.0.0`. Patched version named by the advisory: `13.1.0`.
- **Why it cannot be fixed by upgrading today:** Pillow 13.1.0 has not been released. PyPI lists `13.0.0` as the newest release (`pip index versions pillow` agrees), and the `13.1.0` JSON endpoint returns 404. Older releases are affected too, so downgrading does not help. Pinning `13.1.0` makes installation fail, which was tried earlier on this branch.
- **What it is:** `ImageMath`'s integer divide and modulo guard against a zero divisor but not `INT32_MIN / -1`. A crafted mode-`I` image (for example a TIFF with 32-bit signed samples) run through `ImageMath` division or modulo by `-1` crashes the process (SIGFPE). The effect is a denial of service. There is no data disclosure or code execution.
- **Severity:** GitHub rates it low. OSV lists CVSS v4 `AV:L/AC:H/AT:P/UI:P` (local attack vector, passive user interaction) with availability impact only, and labels it moderate.
- **Why Pillow is installed:** only as a dependency of `streamlit` (`pillow<14,>=9.2.0`), checked with `pip show pillow` in a clean install. This project does not import `PIL`, and no installed package other than Pillow itself references `ImageMath` (searched every `.py` file in the environment's `site-packages`). Streamlit uses Pillow for image display, not `ImageMath`.
- **Exposure:** the vulnerable code runs only if something calls `ImageMath` division or modulo on an attacker-supplied image. Nothing in this project or its installed dependencies does. The web service accepts tabular data (CSV, Excel, Parquet), not images.
- **Mitigation:** the exception covers only this one ID (`--ignore-vuln CVE-2026-137940`). Every other vulnerability still fails the build. Do not add `ImageMath` operations on untrusted images to this project.
- **Removal condition:** as soon as Pillow `>= 13.1.0` is on PyPI, `scripts/check_security_exceptions.py` fails CI. Then run `pip install -U pillow`, check the full test suite, set a `pillow>=13.1.0` constraint if Streamlit's resolver allows it, remove the `--ignore-vuln` flag from `.github/workflows/ci.yml` and the `Makefile`, and delete this entry and the matching entry in the script.

This exception is narrow and temporary. It does not mean the project is free of known dependency vulnerabilities.
