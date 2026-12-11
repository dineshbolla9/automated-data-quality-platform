from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from dqp.config import load_ruleset
from dqp.demo_data import generate

ROOT = Path(__file__).resolve().parents[1]
RULESETS = ROOT / "rulesets"


@pytest.fixture(scope="session")
def demo_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("demo")
    generate(d)
    return d


@pytest.fixture(scope="session")
def truth(demo_dir) -> dict:
    return json.loads((demo_dir / "ground_truth.json").read_text())


@pytest.fixture
def ruleset():
    return lambda name: load_ruleset(RULESETS / f"{name}.yaml")


def frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows).astype(str).astype(object)
