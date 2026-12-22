"""Public homepage links citizens and staff to their normal entry points."""

from test_staff import seed_staff, sign_in


def test_public_portal_language_and_navigation(client):
    arabic = client.get("/", follow_redirects=False)
    assert arabic.status_code == 200
    assert 'lang="ar" dir="rtl"' in arabic.text
    assert "أبلغ عن مشكلة" in arabic.text
    assert 'href="/staff/login"' in arabic.text
    assert arabic.text.count('href="https://t.me/balagh_bot_bot"') == 3
    assert 'href="/?lang=en"' in arabic.text
    assert arabic.headers["Cache-Control"] == "no-store"

    english = client.get("/?lang=en")
    assert english.status_code == 200
    assert 'lang="en" dir="ltr"' in english.text
    assert "Report an issue" in english.text
    assert 'href="/staff/login"' in english.text
    assert 'href="/?lang=ar"' in english.text
    assert english.text.count('href="https://t.me/balagh_bot_bot"') == 3
    assert 'lang="ar" dir="rtl"' in client.get("/?lang=unknown").text

    assert client.get("/staff/login").status_code == 200
    assert client.get("/staff", follow_redirects=False).headers["location"] == "/staff/login"
    for asset in ("portal.css", "portal-neighborhood.webp", "portal-arabic-400.woff2", "portal-arabic-700.woff2"):
        assert client.get(f"/static/{asset}").status_code == 200


def test_signed_in_staff_can_enter_queue_from_public_portal(client, sessions):
    seed_staff(sessions, role="admin")
    sign_in(client)
    portal = client.get("/", follow_redirects=False)
    assert portal.status_code == 200
    assert 'class="staff-link" href="/staff"' in portal.text
    assert client.get("/staff").status_code == 200
