"""Large-file performance and real-data tests."""

import time
from pathlib import Path

import pytest

from dqp.config import load_ruleset
from dqp.demo_data import make_large_customers
from dqp.engine import validate
from dqp.io import read_dataset
from tests.conftest import RULESETS

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.slow
def test_large_file_200k_rows(tmp_path):
    path = make_large_customers(tmp_path / "big.csv", 200_000)
    data = read_dataset(path, engine="polars")
    start = time.perf_counter()
    r = validate(data.frame, load_ruleset(RULESETS / "customers.yaml"))
    elapsed = time.perf_counter() - start
    bad_email = r.rule_results.set_index("rule_id").at["email.format", "failed"]
    assert 1500 < bad_email < 2500  # ~1% injected
    assert elapsed < 60, elapsed  # generous bound for CI runners; see docs/performance.md for measured times


@pytest.mark.real
def test_real_uci_incident_log():
    csv = ROOT / "data" / "real" / "incident_event_log.csv"
    if not csv.exists():
        pytest.skip("run scripts/download_uci_incidents.py first")
    r = validate(read_dataset(csv).frame, load_ruleset(RULESETS / "uci_incident_events.yaml"))
    fails = r.rule_results.set_index("rule_id")["failed"]
    assert r.rows == 141_712
    assert fails["incident_state.allowed_values"] == 5  # the five '-100' states
    assert fails["event_key"] == 0
