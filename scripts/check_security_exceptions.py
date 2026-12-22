"""Keep temporary dependency-security exceptions honest.

A `pip-audit --ignore-vuln <ID>` flag hides a known vulnerability. This script stops such a flag
from becoming permanent by checking two things:

1. EXPIRY. For every documented exception, ask PyPI whether a release at or above the advisory's
   patched version now exists. If one does, the exception must be removed (bump the pin, delete the
   flag, delete the entry below), so this script fails.
2. ALLOWLIST. Every `--ignore-vuln` flag found in the CI workflow and the Makefile must be one of the
   documented exceptions below, so a new suppression cannot be added without a recorded reason.

Usage: python scripts/check_security_exceptions.py [--strict]

A PyPI outage prints a warning and passes, unless --strict is given. The audit step that runs next to
this one needs the network as well, so an outage fails that step anyway.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from packaging.version import InvalidVersion, Version

ROOT = Path(__file__).resolve().parents[1]

# Every exception must also be described in docs/security-exceptions.md.
EXCEPTIONS = [
    {
        "id": "CVE-2026-137940",
        "advisory": "GHSA-rr9w-vmjp-9cg9",
        "package": "pillow",
        "fixed_in": "13.1.0",
    },
]

FILES_WITH_IGNORES = [".github/workflows/ci.yml", "Makefile"]
IGNORE_FLAG = re.compile(r"--ignore-vuln[ =]+([A-Za-z0-9-]+)")


def ignored_ids(text: str) -> set[str]:
    """Vulnerability IDs passed to `--ignore-vuln` in a block of text."""
    return set(IGNORE_FLAG.findall(text))


def fixed_releases(releases: dict[str, list[dict]], fixed_in: str) -> list[str]:
    """Final (non pre-release, not fully yanked) versions at or above `fixed_in`, oldest first."""
    floor = Version(fixed_in)
    found = []
    for name, files in releases.items():
        try:
            version = Version(name)
        except InvalidVersion:
            continue
        usable = any(not f.get("yanked", False) for f in files)
        if usable and not version.is_prerelease and version >= floor:
            found.append(version)
    return [str(v) for v in sorted(found)]


def fetch_releases(package: str) -> dict[str, list[dict]]:
    url = f"https://pypi.org/pypi/{package}/json"
    with urllib.request.urlopen(url, timeout=20) as response:
        return json.load(response)["releases"]


def main(argv: list[str]) -> int:
    strict = "--strict" in argv
    known = {e["id"] for e in EXCEPTIONS}
    problems = []

    for relative in FILES_WITH_IGNORES:
        path = ROOT / relative
        if not path.exists():
            continue
        unknown = ignored_ids(path.read_text()) - known
        for vuln_id in sorted(unknown):
            problems.append(
                f"{relative}: --ignore-vuln {vuln_id} is not a documented exception (add it to EXCEPTIONS and docs/security-exceptions.md)"
            )

    for exc in EXCEPTIONS:
        try:
            releases = fetch_releases(exc["package"])
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as error:
            message = f"could not check PyPI for {exc['package']}: {error}"
            if strict:
                problems.append(message)
            else:
                print(f"WARNING: {message}")
            continue
        available = fixed_releases(releases, exc["fixed_in"])
        if available:
            problems.append(
                f"{exc['id']} ({exc['advisory']}): {exc['package']} {', '.join(available)} is now on PyPI. "
                f"Pin {exc['package']}>={exc['fixed_in']}, remove --ignore-vuln {exc['id']}, "
                f"delete the entry from this script and from docs/security-exceptions.md."
            )
        else:
            print(f"ok: {exc['id']} still has no patched {exc['package']} release (>= {exc['fixed_in']}) on PyPI")

    for problem in problems:
        print(f"ERROR: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
