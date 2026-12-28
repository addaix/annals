"""The Share sheet on a page that looks like it holds a key: asked, and asked apart from
``private`` (#285). Drives the real page in Chromium at phone size."""

import re

import pytest

from annals.store import DocStore

pytest.importorskip("openloops.egress")

SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" + "k1L2m3N4o5P6q7R8"  # made up


@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("keys") / "data")
    text = f"# Setup\n\n{SECRET}\n"
    return {
        "base": serve(store),
        "key": store.publish(text=text, title="Setup")["id"],
        "both": store.publish(text=text, title="Mine", tags=["private"])["id"],
    }


@pytest.fixture
def phone(chromium):
    ctx = chromium.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
    )
    yield ctx.new_page()
    ctx.close()


def _make(page, site, which):
    page.goto(f"{site['base']}/d/{site[which]}")
    page.get_by_role("button", name="Share").click()
    page.get_by_role("button", name=re.compile("^One link")).click()
    page.get_by_role("button", name="Make the link").click()


def _asked(page, about):
    said = page.locator(".share-result .err", has_text=about)
    said.wait_for()
    assert SECRET not in said.inner_text()
    return page.get_by_role("button", name="Share it anyway")


def _made(page):
    page.locator(".share-result .copy-field").first.wait_for()


def test_a_page_with_a_key_is_shared_by_one_more_tap(phone, site):
    _make(phone, site, "key")
    _asked(phone, "line 3 (github_token)").click()
    _made(phone)
    phone.get_by_role("button", name="Make the link").click()  # asked again each time
    _asked(phone, "github_token")


def test_a_private_page_with_a_key_is_asked_about_twice(phone, site):
    _make(phone, site, "both")
    _asked(phone, "tagged 'private'").click()
    _asked(phone, "github_token").click()
    _made(phone)


def test_the_question_names_nothing_that_a_program_sends(phone, site):
    """The button is the way on, so the sheet leaves out the API's ``allow_…: true`` (#294)."""
    _make(phone, site, "both")
    said = phone.locator(".share-result .err")
    for about in ("tagged 'private'", "line 3 (github_token)"):
        anyway = _asked(phone, about)
        text = said.inner_text()
        assert "allow_" not in text and "true" not in text, text
        anyway.click()
    _made(phone)
