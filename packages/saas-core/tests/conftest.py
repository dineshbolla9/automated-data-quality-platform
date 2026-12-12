"""Test fixtures: a throw-away PostgreSQL database per test session, a fresh app per test."""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import create_engine, text

from saas_core.core import Core
from saas_core.db import Base
from saas_core.emailer import MemoryEmailer
from saas_core.settings import CoreSettings

ADMIN_URL = os.getenv("TEST_DATABASE_ADMIN_URL", "postgresql+psycopg://itsi:itsi_dev_only@localhost:55432/postgres")
PASSWORD = "correct horse battery staple"


@pytest.fixture(scope="session")
def database_url() -> str:
    name = f"saascore_test_{uuid.uuid4().hex[:8]}"
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    url = ADMIN_URL.rsplit("/", 1)[0] + f"/{name}"
    eng = create_engine(url)
    import saas_core.models  # noqa: F401 - register tables

    Base.metadata.create_all(eng)
    eng.dispose()
    yield url
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


def make_settings(url: str, **overrides) -> CoreSettings:
    base = dict(
        database_url=url,
        secret_key="t" * 40,
        app_base_url="http://testserver",
        environment="test",
        cookie_secure=False,
        auth_rate_limit=1000,
    )
    base.update(overrides)
    return CoreSettings(**base)


@pytest.fixture
def core_factory(database_url):
    created: list[Core] = []

    def factory(**overrides) -> Core:
        core = Core(make_settings(database_url, **overrides), emailer=MemoryEmailer())
        created.append(core)
        return core

    yield factory
    eng = create_engine(database_url)
    with eng.begin() as c:
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    eng.dispose()


@pytest.fixture
def core(core_factory) -> Core:
    return core_factory()


@pytest.fixture
def app(core):
    return core.create_app("test", routers=[])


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


async def new_client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"X-CSRF-Protection": "1"},
    )


async def signup(app, core, email: str, login: bool = True) -> Account:
    client = await new_client(app)
    r = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "full_name": "T"})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    token = token_from(core.emailer.outbox, "/verify?token=", email)
    r = await client.post("/api/auth/verify", json={"token": token})
    assert r.status_code == 200, r.text
    if login:
        r = await client.post("/api/auth/login", data={"username": email, "password": PASSWORD})
        assert r.status_code == 204, r.text
    return Account(client, email, uid)


@pytest.fixture
async def alice(app, core) -> AsyncIterator[Account]:
    acc = await signup(app, core, "alice@example.com")
    yield acc
    await acc.client.aclose()


@pytest.fixture
async def bob(app, core) -> AsyncIterator[Account]:
    acc = await signup(app, core, "bob@example.com")
    yield acc
    await acc.client.aclose()
