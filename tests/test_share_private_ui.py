"""The Share sheet on a document tagged ``private``: refused, then "Share it anyway" (#197).

One tap overrides one attempt: the next "Make the link" is refused again, and changing a
choice takes the button away (what it would share is no longer what was refused). Drives
the real page in Chromium at phone size; skips where Playwright or a browser is missing.
"""

import re

import pytest

from annals.store import DocStore

PHONE = {"width": 390, "height": 844}


@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("private") / "data")
    secret = store.publish(text="# Notes\n\nmine", title="Notes", tags=["private"])
    return {"base": serve(store), "secret": secret}


@pytest.fixture
def phone(chromium):
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    page = ctx.new_page()
    yield page
    ctx.close()


def _open_sheet(page, site):
    page.goto(f"{site['base']}/d/{site['secret']['id']}")
    page.get_by_role("button", name="Share").click()
    page.get_by_role("button", name=re.compile("^One link")).click()


def _refused(page):
    page.locator(".share-result .err").wait_for()
    return page.locator(".share-result .err").inner_text()


def test_a_private_document_is_refused_and_one_tap_shares_it_once(phone, site):
    _open_sheet(phone, site)
    anyway = phone.get_by_role("button", name="Share it anyway")
    phone.get_by_role("button", name="Make the link").click()
    assert "tagged 'private'" in _refused(phone)
    assert anyway.is_visible()

    anyway.click()
    field = phone.locator(".share-result .copy-field").first
    field.wait_for()
    assert "/shared/" in field.locator("input").input_value()
    assert anyway.count() == 0

    phone.get_by_role("button", name="Make the link").click()  # no override left over
    assert "tagged 'private'" in _refused(phone)


def test_changing_a_choice_takes_the_override_away(phone, site):
    _open_sheet(phone, site)
    phone.get_by_role("button", name="Make the link").click()
    _refused(phone)
    anyway = phone.get_by_role("button", name="Share it anyway")
    assert anyway.is_visible()
    phone.get_by_label("Password (optional)").fill("tide-pool-2026")
    assert anyway.count() == 0


def test_share_it_anyway_resends_the_request_refused(phone, site):
    """A choice changed in code (Generate) fires no event: the button still sends what was
    refused, never what the form holds now."""
    _open_sheet(phone, site)
    phone.get_by_role("button", name="Make the link").click()
    _refused(phone)
    phone.get_by_role("button", name="Generate").click()
    assert phone.get_by_label("Password (optional)").input_value()
    phone.get_by_role("button", name="Share it anyway").click()
    phone.locator(".share-result .copy-field").first.wait_for()
    # no password was refused, so none is sent and none is shown
    assert phone.get_by_role("button", name="Copy the password").count() == 0
