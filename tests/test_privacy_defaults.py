"""Privacy defaults: the Streamlit app must not send usage statistics unless a user opts in."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_streamlit_usage_statistics_are_off_by_default():
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
    assert config["browser"]["gatherUsageStats"] is False


def test_docker_ui_command_also_disables_usage_statistics():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "--browser.gatherUsageStats=false" in compose
