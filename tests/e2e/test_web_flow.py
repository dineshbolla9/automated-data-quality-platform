"""End-to-end test of the Data Quality web app in a real browser (Playwright, Chromium).

Runs against a running stack, e.g. `docker compose --profile service up -d --build`:

    E2E_BASE_URL=http://localhost:3200 E2E_MAILHOG_URL=http://localhost:8027 pytest tests/e2e

Skipped when E2E_BASE_URL is not set. Creates a throwaway account with a random password.
"""

from __future__ import annotations

import os
import quopri
import re
import secrets
import time

import httpx
import pytest

BASE = os.getenv("E2E_BASE_URL", "").rstrip("/")
MAILHOG = os.getenv("E2E_MAILHOG_URL", "http://localhost:8027").rstrip("/")

pytestmark = pytest.mark.skipif(not BASE, reason="set E2E_BASE_URL to run the browser tests")


def verification_link(email: str) -> str:
    local = email.split("@")[0]
    for _ in range(30):
        for m in httpx.get(f"{MAILHOG}/api/v2/messages").json()["items"]:
            if local in str(m["To"]):
                body = quopri.decodestring(m["Content"]["Body"]).decode()
                return re.search(r"https?://\S+/verify\?token=[\w\-\.]+", body).group(0)
        time.sleep(1)
    raise AssertionError("verification e-mail did not arrive")


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(base_url=BASE, accept_downloads=True, viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    errors: list[str] = []
    csp_violations: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    # Survives navigations (unlike a window variable); every test then doubles as a CSP regression check.
    pg.expose_function("reportCspViolation", lambda v: csp_violations.append(v))
    pg.add_init_script(
        "document.addEventListener('securitypolicyviolation',e => window.reportCspViolation(e.violatedDirective + ' ' + e.blockedURI));"
    )
    yield pg
    ctx.close()
    assert not errors, f"JavaScript errors in the page: {errors}"
    assert not csp_violations, f"Content-Security-Policy violations: {csp_violations}"


def test_pages_send_a_nonce_based_content_security_policy(page):
    resp = page.goto("/login")
    csp = resp.headers.get("content-security-policy", "")
    nonce = re.search(r"script-src[^;]*'nonce-([^']+)'", csp)
    assert nonce, f"no script nonce in CSP: {csp!r}"
    for directive in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "base-uri 'self'"):
        assert directive in csp
    assert "'unsafe-eval'" not in csp and "script-src 'unsafe-inline'" not in csp
    # The nonce in the header is the one on the page's scripts, and a second request gets a different one.
    assert nonce.group(1) in set(re.findall(r'<script[^>]*nonce="([^"]+)"', resp.text()))
    other = page.goto("/login").headers.get("content-security-policy", "")
    assert re.search(r"'nonce-([^']+)'", other).group(1) != nonce.group(1)


def test_signed_out_visitor_is_sent_to_sign_in(page):
    page.goto("/app")
    page.wait_for_url(re.compile(r"/login"))
    assert page.get_by_role("heading", name="Sign in").is_visible()


def test_sign_up_check_sample_data_and_download_report(page):
    from playwright.sync_api import expect

    email, password = f"e2e-{secrets.token_hex(4)}@example.com", secrets.token_urlsafe(18)

    page.goto("/register")
    page.get_by_label("Full name").fill("E2E Tester")
    page.get_by_label("Work email").fill(email)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Create account").click()
    expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
    link = verification_link(email)
    page.goto(link[link.index("/verify") :])  # same app, whatever host the e-mail names
    expect(page.get_by_role("heading", name="Email verified")).to_be_visible()

    page.goto("/login")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="New organisation")).to_be_visible()
    page.get_by_label("Name").fill("E2E Data Team")
    page.get_by_role("button", name="Create organisation").click()

    # the sample workspace uploads a synthetic file with injected problems and runs the first check
    page.get_by_role("button", name="Create sample workspace").click()
    expect(page.get_by_text("Quality score")).to_be_visible(timeout=90_000)
    expect(page.get_by_role("heading", name="Issues")).to_be_visible()
    with page.expect_download() as dl:
        page.locator("a[download]").first.click()
    assert dl.value.path().stat().st_size > 0

    for tab, heading in [("Files", "Upload a file"), ("Rules", "Versions"), ("History", None), ("Settings", None)]:
        page.get_by_role("tab", name=tab).click()
        if heading:
            expect(page.get_by_role("heading", name=heading)).to_be_visible()
