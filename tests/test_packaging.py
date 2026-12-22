"""Packaging metadata must declare what the code imports, so `pip install dqp` works on its own.

A previous build declared no dependencies: the wheel installed, then the CLI crashed with
`No module named 'numpy'`. These tests fail if that can happen again.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "dqp"
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]

# import name -> distribution name, where they differ
DIST_FOR_IMPORT = {"yaml": "PyYAML"}
# Provided by the multi-tenant service environment (requirements-service.txt), not by the CLI install.
SERVICE_ONLY = {"sqlalchemy", "starlette", "saas_core", "fastapi_users", "alembic", "psycopg"}


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_names(requirements: list[str]) -> set[str]:
    return {normalise(re.split(r"[<>=!~ ;\[]", r, maxsplit=1)[0]) for r in requirements}


def third_party_imports(files) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for file in files:
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            else:
                continue
            for name in names:
                if name not in sys.stdlib_module_names and name not in {"dqp", "__future__"}:
                    found.setdefault(name, set()).add(file.name)
    return found


def test_core_imports_are_declared_dependencies():
    core_files = [f for f in SRC.rglob("*.py") if "service" not in f.relative_to(SRC).parts and f.name != "api.py"]
    declared = requirement_names(PYPROJECT["dependencies"])
    missing = {
        name: sorted(where) for name, where in third_party_imports(core_files).items() if normalise(DIST_FOR_IMPORT.get(name, name)) not in declared
    }
    assert not missing, f"imported but not in [project].dependencies: {missing}"


def test_api_imports_are_in_the_api_extra():
    declared = requirement_names(PYPROJECT["dependencies"]) | requirement_names(PYPROJECT["optional-dependencies"]["api"])
    imports = third_party_imports([SRC / "api.py"])
    missing = {name for name in imports if normalise(DIST_FOR_IMPORT.get(name, name)) not in declared and name not in SERVICE_ONLY}
    assert not missing, f"dqp.api imports {missing} which are in neither dependencies nor the api extra"


def test_pinned_requirements_satisfy_declared_minimums():
    """requirements.txt pins what CI tests; the declared floors must not be higher than those pins."""
    from packaging.requirements import Requirement
    from packaging.version import Version

    pins = {}
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==")
            pins[normalise(name)] = Version(version)
    extras = PYPROJECT["optional-dependencies"]
    for requirement in [*PYPROJECT["dependencies"], *extras["api"], *extras["ui"]]:
        parsed = Requirement(requirement)
        pinned = pins.get(normalise(parsed.name))
        assert pinned is not None, f"{parsed.name} is declared but not pinned in requirements.txt"
        assert pinned in parsed.specifier, f"requirements.txt pins {parsed.name}=={pinned}, outside the declared range {parsed.specifier}"
