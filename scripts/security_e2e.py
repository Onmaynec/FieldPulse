"""Browser regression for the real server-side session lifecycle."""
import os
from playwright.sync_api import sync_playwright, expect

ROOT = os.getenv("FP_BASE_URL", "http://localhost:8000")
PASSWORD = os.getenv("DEMO_PASSWORD", "FieldPulseDemo!2026")


def login(page, email):
    page.goto(ROOT, wait_until="domcontentloaded")
    page.locator('#login-form [name="email"]').fill(email)
    page.locator('#login-form [name="password"]').fill(PASSWORD)
    page.locator('#login-form button[type="submit"]').click()
    expect(page.locator("#shell")).to_be_visible(timeout=20000)
    expect(page.locator(".page-head h1")).to_be_visible(timeout=20000)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        first = browser.new_context()
        second = browser.new_context()
        a, b = first.new_page(), second.new_page()
        errors = []
        a.on("pageerror", lambda exc: errors.append(str(exc)))
        b.on("pageerror", lambda exc: errors.append(str(exc)))
        login(a, "client-a@fieldpulse.local")
        login(b, "client-a@fieldpulse.local")
        a.locator('[data-page="security"]').click()
        expect(a.locator('button[data-revoke-session][data-current="true"]')).to_be_visible(timeout=20000)
        before = a.locator('button[data-revoke-session]').count()
        assert before >= 2
        a.once("dialog", lambda d: d.accept())
        a.locator('button[data-revoke-session][data-current="false"]').first.click()
        expect(a.locator('button[data-revoke-session]')).to_have_count(before-1, timeout=20000)
        assert b.request.get(ROOT+"/api/v1/auth/me").status == 401
        b.reload(wait_until="domcontentloaded")
        expect(b.locator("#login")).to_be_visible()
        a.locator('[data-mfa="start"]').click()
        expect(a.locator("#mfa-form")).to_be_visible()
        a.locator("#mfa-form [name=password]").fill(PASSWORD)
        a.locator("#mfa-form button[type=submit]").click()
        expect(a.locator("#modal-root code")).to_be_visible(timeout=20000)
        expect(a.locator('#mfa-form [name=code]')).to_be_visible()
        a.locator(".modal-close").click()  # do not activate MFA for the shared fixture
        a.locator("#logout").click()
        expect(a.locator("#login")).to_be_visible()
        expect(a.locator("#content")).to_be_empty()
        assert not errors, errors
        first.close()
        second.close()
        browser.close()
    print("Security browser E2E: session list, revocation, MFA enrollment and local lock OK")


if __name__ == "__main__":
    main()
