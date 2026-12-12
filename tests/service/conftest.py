"""Fixtures for the Verenta Data Quality web service: a throw-away PostgreSQL database (migrated with Alembic), an app per test
with the background worker disabled (tests run jobs explicitly with `run_once`), and signed-in users.

Needs PostgreSQL. Locally: `docker compose --profile service up -d db` (or set TEST_DATABASE_ADMIN_URL). Skipped with a
clear reason when no server is reachable; CI always provides one.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from dqp.service.main import create_app
from dqp.service.settings import ServiceSettings
from dqp.service.worker import run_once
from saas_core.db import Base
from saas_core.emailer import MemoryEmailer
from saas_core.settings import CoreSettings

ROOT = Path(__file__).resolve().parents[2]
ADMIN_URL = os.getenv("TEST_DATABASE_ADMIN_URL", "postgresql+psycopg://itsi:itsi_dev_only@localhost:55432/postgres")
PASSWORD = "correct horse battery staple"


@pytest.fixture(scope="session")
def database_url():
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            name = f"dq_test_{uuid.uuid4().hex[:8]}"
            c.execute(text(f'CREATE DATABASE "{name}"'))
    except OperationalError:
        if os.getenv("DQ_REQUIRE_DATABASE"):  # CI: a missing database is a failure, not a skip
            raise
        pytest.skip("PostgreSQL is not reachable (start it with `docker compose --profile service up -d db`)")
    url = ADMIN_URL.rsplit("/", 1)[0] + f"/{name}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")  # the real migrations, not create_all
    yield url
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def svc(tmp_path) -> ServiceSettings:
    return ServiceSettings(data_dir=tmp_path / "tenants", max_upload_mb=1, run_worker=False)


@pytest.fixture
def app(database_url, svc):
    settings = CoreSettings(
        database_url=database_url,
        secret_key="t" * 40,
        app_base_url="http://testserver",
        environment="test",
        cookie_secure=False,
        auth_rate_limit=1000,
    )
    application = create_app(settings, svc, emailer=MemoryEmailer())
    yield application
    eng = create_engine(database_url)
    with eng.begin() as c:
        c.execute(text(f"TRUNCATE {', '.join(t.name for t in Base.metadata.sorted_tables)} RESTART IDENTITY CASCADE"))
    eng.dispose()


@pytest.fixture
def work(app):
    """Run every queued job (what the background worker does)."""

    def run() -> int:
        n = 0
        while run_once(app.state.core.db, app.state.svc):
            n += 1
        return n

    return run


@dataclass
class Account:
    client: httpx.AsyncClient
    email: str
    id: str


def token_from(outbox, kind: str, to: str) -> str:
    for mail in reversed(outbox):
        if mail.to == to and kind in mail.body:
            return re.search(r"token=([\w\-.]+)", mail.body).group(1)
    raise AssertionError(f"no {kind} e-mail to {to}")


def client_for(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver", headers={"X-CSRF-Protection": "1"})


async def signup(app, email: str) -> Account:
    client = client_for(app)
    r = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "full_name": "T"})
    assert r.status_code == 201, r.text
    outbox = app.state.core.emailer.outbox
    assert (await client.post("/api/auth/verify", json={"token": token_from(outbox, "/verify?token=", email)})).status_code == 200
    assert (await client.post("/api/auth/login", data={"username": email, "password": PASSWORD})).status_code == 204
    return Account(client, email, r.json()["id"])


@pytest.fixture
async def alice(app):
    acc = await signup(app, "alice@example.com")
    yield acc
    await acc.client.aclose()


@pytest.fixture
async def bob(app):
    acc = await signup(app, "bob@example.com")
    yield acc
    await acc.client.aclose()
