"""Tenant isolation, role-based access, invitations, API keys, audit log and account deletion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from conftest import PASSWORD, new_client, signup, token_from
from sqlalchemy import create_engine, text


async def make_org(acc, name="Acme") -> str:
    r = await acc.client.post("/api/orgs", json={"name": name})
    assert r.status_code == 201, r.text
    assert r.json()["role"] == "owner"
    return r.json()["id"]


async def join(org_id, owner, member, core, role):
    r = await owner.client.post(f"/api/orgs/{org_id}/invitations", json={"email": member.email, "role": role})
    assert r.status_code == 201, r.text
    token = token_from(core.emailer.outbox, "/invitations/accept?token=", member.email)
    r = await member.client.post("/api/invitations/accept", json={"token": token})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == role


# ---- tenant isolation -------------------------------------------------------------------------


async def test_other_tenants_resources_are_invisible(alice, bob):
    a_org = await make_org(alice, "Alice Ltd")
    b_org = await make_org(bob, "Bob plc")
    key = (await alice.client.post(f"/api/orgs/{a_org}/api-keys", json={"name": "k", "role": "viewer"})).json()
    inv = (await alice.client.post(f"/api/orgs/{a_org}/invitations", json={"email": "z@example.com"})).json()

    assert [o["id"] for o in (await bob.client.get("/api/orgs")).json()] == [b_org]
    probes = [
        ("GET", f"/api/orgs/{a_org}", None),
        ("PATCH", f"/api/orgs/{a_org}", {"name": "pwned"}),
        ("DELETE", f"/api/orgs/{a_org}", None),
        ("GET", f"/api/orgs/{a_org}/members", None),
        ("PATCH", f"/api/orgs/{a_org}/members/{alice.id}", {"role": "viewer"}),
        ("DELETE", f"/api/orgs/{a_org}/members/{alice.id}", None),
        ("GET", f"/api/orgs/{a_org}/invitations", None),
        ("POST", f"/api/orgs/{a_org}/invitations", {"email": "bob@example.com", "role": "owner"}),
        ("DELETE", f"/api/orgs/{a_org}/invitations/{inv['id']}", None),
        ("GET", f"/api/orgs/{a_org}/api-keys", None),
        ("POST", f"/api/orgs/{a_org}/api-keys", {"name": "x"}),
        ("DELETE", f"/api/orgs/{a_org}/api-keys/{key['id']}", None),
        ("GET", f"/api/orgs/{a_org}/audit", None),
    ]
    for method, url, body in probes:
        r = await bob.client.request(method, url, json=body)
        assert r.status_code == 404, (method, url, r.status_code)
    # Bob cannot reach Alice's sub-resources through his own organisation either.
    assert (await bob.client.delete(f"/api/orgs/{b_org}/api-keys/{key['id']}")).status_code == 404
    assert (await bob.client.delete(f"/api/orgs/{b_org}/invitations/{inv['id']}")).status_code == 404
    assert (await bob.client.patch(f"/api/orgs/{b_org}/members/{alice.id}", json={"role": "viewer"})).status_code == 404
    # Nothing changed for Alice.
    assert (await alice.client.get(f"/api/orgs/{a_org}")).json()["name"] == "Alice Ltd"


async def test_api_key_is_bound_to_its_organisation(app, alice, bob):
    a_org = await make_org(alice)
    b_org = await make_org(bob)
    key = (await bob.client.post(f"/api/orgs/{b_org}/api-keys", json={"name": "ci", "role": "admin"})).json()["key"]
    anon = await new_client(app)
    assert (await anon.get(f"/api/orgs/{b_org}", headers={"X-API-Key": key})).status_code == 200
    assert (await anon.get(f"/api/orgs/{a_org}", headers={"X-API-Key": key})).status_code == 404
    assert (await anon.get(f"/api/orgs/{b_org}", headers={"X-API-Key": key + "x"})).status_code == 401
    assert (await anon.get(f"/api/orgs/{b_org}")).status_code == 401


# ---- roles -----------------------------------------------------------------------------------


async def test_viewer_permissions(app, core, alice, bob):
    org = await make_org(alice)
    await join(org, alice, bob, core, "viewer")
    assert (await bob.client.get(f"/api/orgs/{org}/members")).status_code == 200
    for method, url, body in [
        ("PATCH", f"/api/orgs/{org}", {"name": "x"}),
        ("POST", f"/api/orgs/{org}/invitations", {"email": "c@example.com"}),
        ("POST", f"/api/orgs/{org}/api-keys", {"name": "x"}),
        ("GET", f"/api/orgs/{org}/audit", None),
        ("DELETE", f"/api/orgs/{org}", None),
        ("DELETE", f"/api/orgs/{org}/members/{alice.id}", None),
    ]:
        assert (await bob.client.request(method, url, json=body)).status_code == 403, (method, url)


async def test_admin_cannot_touch_ownership(app, core, alice, bob):
    org = await make_org(alice)
    await join(org, alice, bob, core, "admin")
    assert (await bob.client.patch(f"/api/orgs/{org}/members/{bob.id}", json={"role": "owner"})).status_code == 403
    assert (await bob.client.patch(f"/api/orgs/{org}/members/{alice.id}", json={"role": "viewer"})).status_code == 403
    assert (await bob.client.delete(f"/api/orgs/{org}/members/{alice.id}")).status_code == 403
    r = await bob.client.post(f"/api/orgs/{org}/invitations", json={"email": "c@example.com", "role": "owner"})
    assert r.status_code == 403
    assert (await bob.client.delete(f"/api/orgs/{org}")).status_code == 403
    r = await bob.client.post(f"/api/orgs/{org}/invitations", json={"email": "c@example.com", "role": "analyst"})
    assert r.status_code == 201


async def test_last_owner_cannot_leave_or_be_demoted(app, core, alice, bob):
    org = await make_org(alice)
    assert (await alice.client.patch(f"/api/orgs/{org}/members/{alice.id}", json={"role": "admin"})).status_code == 409
    assert (await alice.client.delete(f"/api/orgs/{org}/members/{alice.id}")).status_code == 409
    await join(org, alice, bob, core, "viewer")
    assert (await alice.client.patch(f"/api/orgs/{org}/members/{bob.id}", json={"role": "owner"})).status_code == 200
    assert (await alice.client.delete(f"/api/orgs/{org}/members/{alice.id}")).status_code == 204
    assert (await alice.client.get(f"/api/orgs/{org}")).status_code == 404


async def test_api_keys_cannot_administer(app, alice):
    org = await make_org(alice)
    key = (await alice.client.post(f"/api/orgs/{org}/api-keys", json={"name": "k", "role": "admin"})).json()["key"]
    anon = await new_client(app)
    h = {"X-API-Key": key}
    assert (await anon.get(f"/api/orgs/{org}/audit", headers=h)).status_code == 200
    assert (await anon.post(f"/api/orgs/{org}/api-keys", json={"name": "x"}, headers=h)).status_code == 403
    assert (await anon.post(f"/api/orgs/{org}/invitations", json={"email": "c@example.com"}, headers=h)).status_code == 403
    assert (await anon.delete(f"/api/orgs/{org}", headers=h)).status_code == 403
    assert (await alice.client.post(f"/api/orgs/{org}/api-keys", json={"name": "o", "role": "owner"})).status_code == 422


async def test_api_key_hashed_and_revocable(app, alice, database_url):
    org = await make_org(alice)
    created = (await alice.client.post(f"/api/orgs/{org}/api-keys", json={"name": "k"})).json()
    eng = create_engine(database_url)
    with eng.connect() as c:
        stored = c.execute(text("select key_hash from api_keys")).scalar_one()
    eng.dispose()
    assert created["key"] not in stored and len(stored) == 64
    listed = (await alice.client.get(f"/api/orgs/{org}/api-keys")).json()
    assert "key" not in listed[0]
    assert (await alice.client.delete(f"/api/orgs/{org}/api-keys/{created['id']}")).status_code == 204
    anon = await new_client(app)
    assert (await anon.get(f"/api/orgs/{org}", headers={"X-API-Key": created["key"]})).status_code == 401


# ---- invitations -----------------------------------------------------------------------------


async def test_invitation_rules(app, core, alice, bob, database_url):
    org = await make_org(alice)
    await alice.client.post(f"/api/orgs/{org}/invitations", json={"email": "carol@example.com"})
    token = token_from(core.emailer.outbox, "/invitations/accept?token=", "carol@example.com")
    # Sent to Carol, so Bob cannot use it.
    assert (await bob.client.post("/api/invitations/accept", json={"token": token})).status_code == 403
    carol = await signup(app, core, "carol@example.com")
    assert (await carol.client.post("/api/invitations/accept", json={"token": token})).status_code == 200
    # Single use.
    assert (await carol.client.post("/api/invitations/accept", json={"token": token})).status_code == 400
    # Expired invitations are refused.
    await alice.client.post(f"/api/orgs/{org}/invitations", json={"email": bob.email})
    token = token_from(core.emailer.outbox, "/invitations/accept?token=", bob.email)
    eng = create_engine(database_url)
    with eng.begin() as c:
        c.execute(text("update invitations set expires_at = :t"), {"t": datetime.now(UTC) - timedelta(seconds=1)})
    eng.dispose()
    assert (await bob.client.post("/api/invitations/accept", json={"token": token})).status_code == 400
    # Already a member.
    r = await alice.client.post(f"/api/orgs/{org}/invitations", json={"email": "CAROL@example.com"})
    assert r.status_code == 409


# ---- audit -----------------------------------------------------------------------------------


async def test_audit_trail_records_and_is_append_only(app, core, alice, bob):
    org = await make_org(alice)
    await join(org, alice, bob, core, "viewer")
    await alice.client.patch(f"/api/orgs/{org}/members/{bob.id}", json={"role": "analyst"})
    events = (await alice.client.get(f"/api/orgs/{org}/audit")).json()
    actions = [e["action"] for e in events]
    assert actions[:4] == ["member.role_changed", "invitation.accepted", "invitation.created", "org.created"]
    assert events[0]["details"] == {"from": "viewer", "to": "analyst"}
    assert (await alice.client.delete(f"/api/orgs/{org}/audit")).status_code == 405


# ---- deletion --------------------------------------------------------------------------------


async def test_org_deletion_runs_product_hooks_and_keeps_audit(app, core, alice, database_url):
    purged = []

    async def hook(session, org_id):
        purged.append(org_id)

    core.org_deletion_hooks.append(hook)
    org = await make_org(alice)
    assert (await alice.client.delete(f"/api/orgs/{org}")).status_code == 204
    assert [str(p) for p in purged] == [org]
    assert (await alice.client.get(f"/api/orgs/{org}")).status_code == 404
    eng = create_engine(database_url)
    with eng.connect() as c:
        n = c.execute(text("select count(*) from audit_events where org_id = :o"), {"o": org}).scalar_one()
    eng.dispose()
    assert n >= 2  # created + deleted survive the organisation


async def test_account_deletion(app, core, alice, bob, database_url):
    solo = await make_org(alice, "Solo")
    shared = await make_org(alice, "Shared")
    await join(shared, alice, bob, core, "viewer")
    assert (await alice.client.post("/api/me/delete", json={"password": "wrong"})).status_code == 400
    # Only owner of an organisation that has other members: must hand over ownership first.
    assert (await alice.client.post("/api/me/delete", json={"password": PASSWORD})).status_code == 409
    await alice.client.patch(f"/api/orgs/{shared}/members/{bob.id}", json={"role": "owner"})
    assert (await alice.client.post("/api/me/delete", json={"password": PASSWORD})).status_code == 204
    eng = create_engine(database_url)
    with eng.connect() as c:
        assert c.execute(text("select count(*) from users where email = :e"), {"e": alice.email}).scalar_one() == 0
        assert c.execute(text("select count(*) from organizations where id = :o"), {"o": solo}).scalar_one() == 0
        assert c.execute(text("select count(*) from organizations where id = :o"), {"o": shared}).scalar_one() == 1
    eng.dispose()
    assert [m["email"] for m in (await bob.client.get(f"/api/orgs/{shared}/members")).json()] == [bob.email]
