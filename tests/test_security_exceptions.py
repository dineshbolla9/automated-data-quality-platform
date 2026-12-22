"""The temporary security-exception guard (scripts/check_security_exceptions.py). No network needed."""

from __future__ import annotations

import importlib.util
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_security_exceptions", ROOT / "scripts" / "check_security_exceptions.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def files(*yanked: bool) -> list[dict]:
    return [{"yanked": y} for y in yanked]


def test_no_patched_release_means_the_exception_stands():
    releases = {"12.3.0": files(False), "13.0.0": files(False)}
    assert guard.fixed_releases(releases, "13.1.0") == []


def test_patched_release_is_detected_and_sorted():
    releases = {"13.0.0": files(False), "13.2.0": files(False), "13.1.0": files(False)}
    assert guard.fixed_releases(releases, "13.1.0") == ["13.1.0", "13.2.0"]


def test_prereleases_yanked_and_invalid_versions_do_not_count():
    releases = {
        "13.1.0rc1": files(False),  # pre-release of the fix is not a usable fix
        "13.1.0": files(True, True),  # yanked: not installable by default
        "not-a-version": files(False),
    }
    assert guard.fixed_releases(releases, "13.1.0") == []


def test_release_with_one_unyanked_file_counts():
    assert guard.fixed_releases({"13.1.0": files(True, False)}, "13.1.0") == ["13.1.0"]


def test_ignored_ids_are_found_in_workflow_text():
    text = "pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940\npip-audit --ignore-vuln=GHSA-aaaa-bbbb-cccc -r x"
    assert guard.ignored_ids(text) == {"CVE-2026-137940", "GHSA-aaaa-bbbb-cccc"}
    assert guard.ignored_ids("pip-audit -r requirements.txt") == set()


def test_repository_only_ignores_documented_exceptions():
    """The real CI workflow and Makefile must not suppress anything that is not on the documented list."""
    known = {e["id"] for e in guard.EXCEPTIONS}
    for relative in guard.FILES_WITH_IGNORES:
        path = ROOT / relative
        assert guard.ignored_ids(path.read_text()) <= known, relative


def test_every_exception_is_documented():
    doc = (ROOT / "docs" / "security-exceptions.md").read_text()
    for exc in guard.EXCEPTIONS:
        assert exc["id"] in doc
        assert exc["advisory"] in doc
        assert exc["fixed_in"] in doc


def test_expired_exception_fails_the_check(monkeypatch, capsys):
    monkeypatch.setattr(guard, "fetch_releases", lambda package: {"13.1.0": files(False)})
    assert guard.main([]) == 1
    assert "remove --ignore-vuln CVE-2026-137940" in capsys.readouterr().out


def test_unpatched_exception_passes(monkeypatch, capsys):
    monkeypatch.setattr(guard, "fetch_releases", lambda package: {"13.0.0": files(False)})
    assert guard.main([]) == 0
    assert "still has no patched" in capsys.readouterr().out


def test_unknown_ignore_flag_fails_the_check(monkeypatch, tmp_path, capsys):
    (tmp_path / "Makefile").write_text("audit:\n\tpip-audit --ignore-vuln CVE-1999-0001\n")
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    monkeypatch.setattr(guard, "fetch_releases", lambda package: {"13.0.0": files(False)})
    assert guard.main([]) == 1
    assert "CVE-1999-0001 is not a documented exception" in capsys.readouterr().out


@pytest.mark.parametrize(("strict", "expected"), [(False, 0), (True, 1)])
def test_pypi_outage_warns_unless_strict(monkeypatch, capsys, strict, expected):
    def down(package):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(guard, "fetch_releases", down)
    assert guard.main(["--strict"] if strict else []) == expected
    assert "could not check PyPI" in capsys.readouterr().out
