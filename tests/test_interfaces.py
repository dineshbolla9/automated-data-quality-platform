"""FastAPI endpoints and the Streamlit app."""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

import dqp.api as api

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "OUTPUT_DIR", tmp_path / "reports")
    monkeypatch.setattr(api, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(api, "HISTORY_DB", tmp_path / "h.sqlite")
    monkeypatch.setattr(api, "RULESET_DIR", ROOT / "rulesets")
    return TestClient(api.app)


def test_health_and_rulesets(client):
    assert client.get("/health").json() == {"status": "ok"}
    names = {r["name"] for r in client.get("/rulesets").json()}
    assert {"customers", "orders", "products", "uci_incident_events"} <= names


def test_validate_and_download(client, demo_dir, tmp_path):
    files = {"file": ("orders.csv", (demo_dir / "orders.csv").read_bytes(), "text/csv")}
    refs = [
        ("reference_files", ("customers.csv", (demo_dir / "customers.csv").read_bytes(), "text/csv")),
        ("reference_files", ("products.csv", (demo_dir / "products.csv").read_bytes(), "text/csv")),
    ]
    r = client.post("/validate", files=[("file", files["file"]), *refs], data={"ruleset": "orders", "clean": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["rows"] == 20000 and body["summary"]["source_file"] == "orders.csv"
    fk = {x["rule_id"]: x["failed"] for x in body["rule_results"]}
    assert fk["customer_fk"] == 25
    xlsx = client.get(body["report_url"])
    assert xlsx.status_code == 200
    assert "Executive Summary" in load_workbook(io.BytesIO(xlsx.content), read_only=True).sheetnames
    assert client.get(body["exceptions_url"]).status_code == 200
    assert client.get(body["cleaned_url"]).status_code == 200
    assert not any((tmp_path / "uploads").iterdir())  # temporary uploads are removed
    assert len(client.get("/history", params={"dataset": "orders"}).json()) == 1


def test_validate_with_uploaded_ruleset(client):
    rs = b"dataset: tiny\ncolumns:\n  a: {type: integer, required: true}\n"
    r = client.post("/validate", files={"file": ("t.csv", b"a,b\n1,p\nx,q\n,r\n", "text/csv"), "ruleset_file": ("r.yaml", rs, "text/yaml")})
    assert r.status_code == 200
    assert r.json()["summary"]["issues_total"] == 2


@pytest.mark.parametrize(
    ("kwargs", "status"),
    [
        ({"files": {"file": ("x.exe", b"MZ", "application/octet-stream")}, "data": {"ruleset": "orders"}}, 415),
        ({"files": {"file": ("x.csv", b"a\n1\n", "text/csv")}, "data": {"ruleset": "../etc/passwd"}}, 422),
        ({"files": {"file": ("x.csv", b"a\n1\n", "text/csv")}, "data": {"ruleset": "nope"}}, 404),
        ({"files": {"file": ("x.csv", b"a\n1\n", "text/csv"), "ruleset_file": ("r.yaml", b"- bad", "text/yaml")}}, 422),
    ],
)
def test_validate_rejects_bad_input(client, kwargs, status):
    assert client.post("/validate", **kwargs).status_code == status


def test_upload_size_limit(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_MB", 0.001)
    r = client.post("/validate", files={"file": ("x.csv", b"a\n" + b"1\n" * 2000, "text/csv")}, data={"ruleset": "orders"})
    assert r.status_code == 413


@pytest.mark.parametrize(("run_id", "status"), [("../../etc", 404), ("zzzzzzzzzzzz", 422), ("0123456789ab", 404)])
def test_report_lookup_is_safe(client, run_id, status):
    assert client.get(f"/reports/{run_id}").status_code in {status, 404}


def test_profile_endpoint(client, demo_dir):
    r = client.post("/profile", files={"file": ("products.csv", (demo_dir / "products.csv").read_bytes(), "text/csv")})
    assert r.status_code == 200 and r.json()["overview"]["rows"] == 120


def test_streamlit_app_runs_validation(demo_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("DQP_DEMO_DIR", str(demo_dir))
    monkeypatch.setenv("DQP_OUTPUT_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("DQP_HISTORY_DB", str(tmp_path / "h.sqlite"))
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=90).run()
    assert not at.exception
    at.button[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    labels = {m.label: m.value for m in at.metric}
    assert labels["Rows"] == "5,008" and labels["Status"] == "FAIL"


def test_cli_profile_suggest_creates_folder_and_never_overwrites(demo_dir, tmp_path):
    from dqp.cli import main
    from dqp.config import load_ruleset

    target = tmp_path / "drafts" / "customers.yaml"
    assert main(["profile", str(demo_dir / "customers.csv"), "--suggest", str(target)]) == 0
    assert load_ruleset(target).columns  # the draft is a valid ruleset
    target.write_text("# edited by hand\n", encoding="utf-8")
    assert main(["profile", str(demo_dir / "customers.csv"), "--suggest", str(target)]) == 1
    assert target.read_text(encoding="utf-8") == "# edited by hand\n"
