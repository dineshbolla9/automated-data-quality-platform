"""End-to-end API behaviour of the Verenta Data Quality web service (PostgreSQL, the real engine, real files)."""

from __future__ import annotations

import hashlib
import io
from datetime import UTC, datetime, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import update

from dqp.service.models import Upload
from dqp.service.worker import purge_expired_originals
from tests.service.conftest import client_for, signup, token_from

pytestmark = pytest.mark.asyncio

RULES = """\
dataset: people
primary_key: [id]
pass_threshold: 95
columns:
  id: {type: integer, required: true}
  email: {required: true, format: email}
  country: {allowed_values: [UK, IE]}
"""
GOOD = b"id,email,country\n1,a@example.com,UK\n2,b@example.com,IE\n3,c@example.com,UK\n"
# duplicate id, malformed e-mail, unknown country, and an e-mail that only needs trimming/lower-casing
BAD = b"id,email,country\n1,a@example.com,UK\n1,not-an-email,FR\n3, C@EXAMPLE.COM ,UK\n"


async def new_org(acc, name="Acme Data") -> str:
    r = await acc.client.post("/api/orgs", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def new_ws(acc, org, name="Customer master") -> str:
    r = await acc.client.post(f"/api/orgs/{org}/workspaces", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def upload(acc, base, data: bytes, name="people.csv"):
    return await acc.client.post(f"{base}/uploads", files={"file": (name, data, "text/csv")})


async def checked_workspace(acc, work):
    """Workspace with the ruleset, a clean file checked first and a worse file checked second (with safe fixes)."""
    org = await new_org(acc)
    ws = await new_ws(acc, org)
    base = f"/api/orgs/{org}/workspaces/{ws}"
    assert (await acc.client.put(f"{base}/ruleset", json={"yaml": RULES, "note": "first"})).status_code == 200
    good = (await upload(acc, base, GOOD, "people_jan.csv")).json()
    bad = (await upload(acc, base, BAD, "people_feb.csv")).json()
    r1 = await acc.client.post(f"{base}/runs", json={"upload_id": good["id"]})
    assert r1.status_code == 202 and r1.json()["status"] == "queued"
    assert work() == 1
    r2 = await acc.client.post(f"{base}/runs", json={"upload_id": bad["id"], "clean": True})
    assert work() == 1
    return org, base, good, bad, r1.json()["id"], r2.json()["id"]


async def test_check_a_file_end_to_end(alice, app, work):
    org, base, good, bad, run1, run2 = await checked_workspace(alice, work)

    first = (await alice.client.get(f"{base}/runs/{run1}")).json()
    assert first["status"] == "succeeded" and first["score"] == 100 and first["passed"] is True
    assert first["issues_total"] == 0 and first["source_file"] == "people_jan.csv" and first["ruleset_version"] == 1
    assert first["previous"] is None and first["alerts"] == []

    second = (await alice.client.get(f"{base}/runs/{run2}")).json()
    assert second["status"] == "succeeded" and second["passed"] is False and second["rows"] == 3
    assert second["issues_total"] >= 3 and second["issues_critical"] >= 1  # duplicate primary key is critical
    assert second["previous"]["id"] == run1
    # history in PostgreSQL: the engine's regression check compared this run with the previous one
    assert {a["type"] for a in second["alerts"]} & {"score_drop", "newly_failing"}
    failing = {r["rule_id"] for r in second["rule_results"] if r["failed"]}
    assert any("email" in r for r in failing) and any("country" in r for r in failing)
    assert set(second["files"]) == {"report.xlsx", "exceptions.csv", "summary.json", "cleaning_log.csv", "cleaned.csv"}
    assert second["summary"]["after_cleaning"]["changes_applied"] >= 1

    # row-level issues point at the spreadsheet row (header = row 1) and can be filtered
    issues = (await alice.client.get(f"{base}/runs/{run2}/issues")).json()
    assert issues["total"] == second["issues_total"]
    rows = {(i["column"], i["source_row"]) for i in issues["items"]}
    assert ("email", "3") in rows and ("country", "3") in rows
    crit = (await alice.client.get(f"{base}/runs/{run2}/issues", params={"severity": "critical"})).json()
    assert crit["total"] == second["issues_critical"] and all(i["severity"] == "critical" for i in crit["items"])

    # downloads
    r = await alice.client.get(f"{base}/runs/{run2}/files/report.xlsx")
    assert r.status_code == 200 and "people_feb" in r.headers["content-disposition"]
    assert "Executive Summary" in load_workbook(io.BytesIO(r.content)).sheetnames
    cleaned = (await alice.client.get(f"{base}/runs/{run2}/files/cleaned.csv")).text
    assert "c@example.com" in cleaned and " C@EXAMPLE.COM " not in cleaned
    assert (await alice.client.get(f"{base}/runs/{run2}/files/..%2F..%2Fetc%2Fpasswd")).status_code == 404
    assert (await alice.client.get(f"{base}/runs/{run1}/files/cleaned.csv")).status_code == 404  # run 1 had no fixes

    # the original upload is untouched and read-only
    ws = app.state.svc.data_dir / "orgs" / org
    stored = next(p for p in ws.rglob("*.csv") if "uploads" in p.parts and hashlib.sha256(p.read_bytes()).hexdigest() == bad["sha256"])
    assert stored.read_bytes() == BAD and oct(stored.stat().st_mode & 0o777) == "0o440"

    trend = (await alice.client.get(f"{base}/history")).json()
    assert next(t["score"] for t in trend) == 100 and len(trend) == 2 and trend[1]["alerts"] >= 1

    actions = {e["action"] for e in (await alice.client.get(f"/api/orgs/{org}/audit")).json()}
    assert {"workspace.created", "upload.created", "ruleset.saved", "run.requested", "run.file_downloaded"} <= actions


async def test_preview_profile_and_draft_ruleset(alice):
    org = await new_org(alice)
    base = f"/api/orgs/{org}/workspaces/{await new_ws(alice, org)}"
    up = (await upload(alice, base, BAD, "Customer export (Feb).csv")).json()
    assert up["rows_read"] == 3 and up["columns"] == ["id", "email", "country"]

    pv = (await alice.client.get(f"{base}/uploads/{up['id']}/preview")).json()
    assert pv["rows_total"] == 3 and pv["rows"][0]["source_row"] == 2 and pv["rows"][2]["email"] == " C@EXAMPLE.COM "

    prof = (await alice.client.get(f"{base}/uploads/{up['id']}/profile")).json()
    assert prof["overview"]["rows"] == 3 and {c["column"] for c in prof["columns"]} == {"id", "email", "country"}

    draft = (await alice.client.post(f"{base}/uploads/{up['id']}/draft-ruleset")).json()["yaml"]
    assert "dataset: Customer_export_Feb" in draft
    # nothing is saved until a person saves it; the draft is a valid ruleset
    assert (await alice.client.get(f"{base}/ruleset")).json() is None
    check = (await alice.client.post(f"{base}/ruleset/check", json={"yaml": draft})).json()
    assert check["valid"] is True and check["columns"] == 3


async def test_ruleset_validation_and_versions(alice):
    org = await new_org(alice)
    base = f"/api/orgs/{org}/workspaces/{await new_ws(alice, org)}"
    bad_yaml = await alice.client.put(f"{base}/ruleset", json={"yaml": "dataset: [unclosed"})
    assert bad_yaml.status_code == 422 and "YAML" in bad_yaml.json()["detail"]
    unknown_key = await alice.client.put(f"{base}/ruleset", json={"yaml": "dataset: x\ncolumns:\n  a: {typo: 1}\n"})
    assert unknown_key.status_code == 422 and "typo" in unknown_key.json()["detail"]
    # the dataset name becomes a folder name: path tricks are refused
    escape = await alice.client.put(f"{base}/ruleset", json={"yaml": "dataset: ../../outside\n"})
    assert escape.status_code == 422 and "dataset" in escape.json()["detail"]
    check = (await alice.client.post(f"{base}/ruleset/check", json={"yaml": "dataset: ../x\n"})).json()
    assert check["valid"] is False

    v1 = (await alice.client.put(f"{base}/ruleset", json={"yaml": RULES})).json()
    same = (await alice.client.put(f"{base}/ruleset", json={"yaml": RULES})).json()
    assert v1["version"] == 1 and same["id"] == v1["id"]  # saving identical text adds no version
    v2 = (await alice.client.put(f"{base}/ruleset", json={"yaml": RULES.replace("95", "90"), "note": "relaxed"})).json()
    assert v2["version"] == 2 and v2["columns"] == 3 and v2["dataset"] == "people"
    versions = (await alice.client.get(f"{base}/rulesets")).json()
    assert [v["version"] for v in versions] == [2, 1] and versions[0]["note"] == "relaxed"


async def test_upload_validation_and_run_preconditions(alice):
    org = await new_org(alice)
    base = f"/api/orgs/{org}/workspaces/{await new_ws(alice, org)}"
    assert (await upload(alice, base, b"a,b\n1,2\n", name="x.exe")).status_code == 400
    assert (await upload(alice, base, b"", name="x.csv")).status_code == 400
    assert (await upload(alice, base, b"x" * (1024 * 1024 + 1), name="big.csv")).status_code == 413
    assert (await upload(alice, base, b"\x00\x01 not a spreadsheet", name="bad.xlsx")).status_code == 400
    up = (await upload(alice, base, GOOD)).json()
    r = await alice.client.post(f"{base}/runs", json={"upload_id": up["id"]})
    assert r.status_code == 409 and "ruleset" in r.json()["detail"]


async def test_failed_run_is_recorded_without_partial_results(alice, app, work):
    org = await new_org(alice)
    base = f"/api/orgs/{org}/workspaces/{await new_ws(alice, org)}"
    await alice.client.put(f"{base}/ruleset", json={"yaml": RULES})
    up = (await upload(alice, base, GOOD)).json()
    run = (await alice.client.post(f"{base}/runs", json={"upload_id": up["id"]})).json()
    # the original disappears between queueing and running (e.g. removed from disk by an operator)
    stored = next(p for p in (app.state.svc.data_dir / "orgs" / org).rglob("*.csv"))
    stored.chmod(0o600)
    stored.unlink()
    assert work() == 1
    detail = (await alice.client.get(f"{base}/runs/{run['id']}")).json()
    assert detail["status"] == "failed" and detail["error"] and detail["score"] is None
    assert detail["rule_results"] == [] and detail["files"] == []
    assert (await alice.client.get(f"{base}/runs/{run['id']}/issues")).status_code == 409


async def test_retention_deletes_originals_but_keeps_results(alice, app, work):
    org, base, good, bad, run1, run2 = await checked_workspace(alice, work)
    assert (await alice.client.patch(base, json={"retention_days": 30})).status_code == 200
    async with app.state.core.db.session_factory() as s:
        await s.execute(update(Upload).where(Upload.id == good["id"]).values(created_at=datetime.now(UTC) - timedelta(days=31)))
        await s.commit()
    assert purge_expired_originals(app.state.core.db, app.state.svc) == 1
    ups = {u["id"]: u for u in (await alice.client.get(f"{base}/uploads")).json()}
    assert ups[good["id"]]["original_deleted_at"] and not ups[bad["id"]]["original_deleted_at"]
    assert (await alice.client.get(f"{base}/uploads/{good['id']}/preview")).status_code == 410
    assert (await alice.client.post(f"{base}/runs", json={"upload_id": good["id"]})).status_code == 410
    assert (await alice.client.get(f"{base}/runs/{run1}")).json()["score"] == 100  # results stay


async def test_organisations_are_isolated(alice, bob, work):
    org, base, good, bad, run1, run2 = await checked_workspace(alice, work)
    bob_org = await new_org(bob, "Bob Ltd")
    for path in (
        "",
        "/uploads",
        f"/uploads/{good['id']}/preview",
        "/ruleset",
        f"/runs/{run2}",
        f"/runs/{run2}/issues",
        f"/runs/{run2}/files/report.xlsx",
    ):
        assert (await bob.client.get(base + path)).status_code in (403, 404), path
    # bob's own organisation id with alice's workspace id
    ws_id = base.rsplit("/", 1)[1]
    assert (await bob.client.get(f"/api/orgs/{bob_org}/workspaces/{ws_id}")).status_code == 404
    assert (await bob.client.get(f"/api/orgs/{bob_org}/workspaces/{ws_id}/runs/{run2}")).status_code == 404
    assert (await bob.client.get(f"/api/orgs/{bob_org}/workspaces")).json() == []


async def test_roles_and_api_keys(alice, app, work):
    org, base, good, bad, run1, run2 = await checked_workspace(alice, work)
    key = (await alice.client.post(f"/api/orgs/{org}/api-keys", json={"name": "nightly export", "role": "analyst"})).json()["key"]
    async with client_for(app) as pipeline:
        assert (await pipeline.post(f"{base}/runs", json={"upload_id": bad["id"]})).status_code == 401
        pipeline.headers["X-API-Key"] = key
        new = await upload(type("A", (), {"client": pipeline}), base, GOOD, "people_mar.csv")
        assert new.status_code == 201
        assert (await pipeline.post(f"{base}/runs", json={"upload_id": new.json()["id"]})).status_code == 202
        assert (await pipeline.delete(base)).status_code == 403  # analyst cannot delete workspaces

    await alice.client.post(f"/api/orgs/{org}/invitations", json={"email": "vic@example.com", "role": "viewer"})
    vic = await signup(app, "vic@example.com")
    token = token_from(app.state.core.emailer.outbox, "/invitations/accept?token=", "vic@example.com")
    assert (await vic.client.post("/api/invitations/accept", json={"token": token})).status_code == 200
    assert (await vic.client.get(f"{base}/runs/{run2}")).status_code == 200
    assert (await vic.client.get(f"{base}/runs/{run2}/files/exceptions.csv")).status_code == 200
    assert (await upload(vic, base, GOOD)).status_code == 403
    assert (await vic.client.put(f"{base}/ruleset", json={"yaml": RULES})).status_code == 403
    assert (await vic.client.post(f"{base}/runs", json={"upload_id": good["id"]})).status_code == 403
    await vic.client.aclose()


async def test_sample_workspace_reproduces_the_documented_demo_result(alice, work):
    """The synthetic customers file with known defects: README reports 218 issues and a FAIL."""
    org = await new_org(alice)
    ws = await alice.client.post(f"/api/orgs/{org}/workspaces/sample")
    assert ws.status_code == 201 and ws.json()["ruleset_version"] == 1 and ws.json()["uploads"] == 1
    base = f"/api/orgs/{org}/workspaces/{ws.json()['id']}"
    assert work() == 1
    run = (await alice.client.get(base)).json()["latest_run"]
    detail = (await alice.client.get(f"{base}/runs/{run['id']}")).json()
    assert detail["status"] == "succeeded" and detail["passed"] is False
    assert detail["rows"] == 5008 and detail["issues_total"] == 218
    assert "cleaned.csv" in detail["files"]


async def test_delete_workspace_removes_its_files(alice, app, work):
    org, base, *_ = await checked_workspace(alice, work)
    root = app.state.svc.data_dir / "orgs" / org
    assert any(root.rglob("report.xlsx"))
    assert (await alice.client.delete(base)).status_code == 204
    assert (await alice.client.get(base)).status_code == 404
    assert not any(root.rglob("*.*"))
