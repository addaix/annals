"""Bulk actions on a pick, in the real page (Chromium at phone size).

Every single-item action now has its pick form: Tags… and Move to bin on the list, Restore
and Delete forever in the bin. One Undo takes back a reversible one; Delete forever asks, and above the
threshold the count must be typed.
"""

import re

import pytest

from annals.catalog import mk_catalog
from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
NAMES = ["Bees", "Tides", "Moss"] + [f"Note {i:02d}" for i in range(11)]


@pytest.fixture
def site(tmp_path, serve):
    store = DocStore(tmp_path / "data")
    ids = {n: store.publish(text=f"# {n}", title=n, filename=f"{n}.md")["id"] for n in NAMES}
    return {"base": serve(store), "store": store, "ids": ids}


@pytest.fixture
def phone(chromium):
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    yield ctx.new_page()
    ctx.close()


def _select(page, base, path="/"):
    page.goto(base + path)
    page.locator("a.card, .card").first.wait_for()
    page.get_by_role("button", name="Select", exact=True).click()
    page.locator(".pick-row").first.wait_for()


def _pick(page, *names):
    for n in names:
        page.get_by_label(f"Pick “{n}”").check()


def _run(page, action):
    """An action of the pick bar: on the bar or in its More."""
    bar = page.locator(".selbar")
    on_bar = bar.get_by_role("button", name=re.compile("^" + action))
    if on_bar.count():
        on_bar.first.click()
        return
    bar.get_by_role("button", name="More").click()
    page.get_by_role("menuitem", name=re.compile("^" + action)).click()


def _toast_clear_of_the_bar(page):
    """The undo toast sits above the docked pick bar, never over its buttons."""
    page.locator(".undo-toast-undo").wait_for()
    toast = page.locator(".undo-toast-undo").bounding_box()
    bar = page.locator(".selbar").bounding_box()
    assert toast["y"] + toast["height"] <= bar["y"] + 1, (toast, bar)


def _tags(site, name):
    return mk_catalog(site["store"]).item("published:" + site["ids"][name])["tags"]


def test_tag_a_pick_adds_to_each_and_one_undo_takes_it_back(phone, site):
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _run(phone, "Tags")
    sheet = phone.locator(".sheet")
    assert "2 documents" in sheet.locator("h3").inner_text()
    sheet.get_by_label("Add a tag to all 2").fill("nature")
    sheet.get_by_label("Add a tag to all 2").press("Enter")
    sheet.get_by_role("button", name="Apply to 2 documents").click()
    phone.wait_for_function("!document.querySelector('.sheet')")
    toast = phone.get_by_text("Tagged 2 documents “nature”")
    toast.wait_for()
    assert _tags(site, "Bees") == ["nature"] and _tags(site, "Tides") == ["nature"]
    assert _tags(site, "Moss") == []
    _toast_clear_of_the_bar(phone)
    phone.get_by_role("button", name="Undo").click()
    phone.wait_for_timeout(600)
    assert _tags(site, "Bees") == [] and _tags(site, "Tides") == []


def test_the_tags_sheet_shows_counts_and_removes_from_all(phone, site):
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _run(phone, "Tags")
    phone.get_by_label("Add a tag to all 2").fill("x")
    phone.get_by_label("Add a tag to all 2").press("Enter")
    phone.get_by_role("button", name="Apply to 2 documents").click()
    phone.wait_for_function("!document.querySelector('.sheet')")
    _toast_clear_of_the_bar(phone)
    phone.get_by_role("button", name="Close notification").click()
    _pick(phone, "Moss")
    _run(phone, "Tags")
    row = phone.locator(".tag-row", has_text="x")
    assert "2 of 3" in row.inner_text()
    assert row.locator("input").evaluate("b => b.indeterminate")
    row.locator("input").click()  # some -> all
    row.locator("input").click()  # all -> none
    phone.get_by_role("button", name="Apply to 3 documents").click()
    phone.get_by_text("Removed “x” from 2 documents").wait_for()
    assert [_tags(site, n) for n in ("Bees", "Tides", "Moss")] == [[], [], []]


def test_move_a_pick_to_the_bin_then_undo(phone, site):
    _select(phone, site["base"])
    _pick(phone, "Bees", "Moss")
    _run(phone, "Move to bin")
    phone.get_by_text("Moved 2 documents to the bin.").wait_for()
    assert site["store"].meta(site["ids"]["Bees"])["in_trash"] is True
    phone.get_by_role("button", name="Undo").click()
    phone.wait_for_timeout(600)
    assert site["store"].meta(site["ids"]["Bees"])["in_trash"] is False
    assert site["store"].meta(site["ids"]["Moss"])["in_trash"] is False


def test_delete_forever_in_the_bin_asks_for_the_typed_count_above_ten(phone, site):
    notes = [n for n in NAMES if n.startswith("Note")]
    for n in notes:
        site["store"].trash(site["ids"][n])
    _select(phone, site["base"], "/trash")
    phone.get_by_label("Pick all shown documents").check()
    _run(phone, "Delete forever")
    sheet = phone.locator(".sheet")
    go = sheet.get_by_role("button", name=re.compile("^Delete 11 documents forever"))
    assert go.is_disabled()
    field = sheet.get_by_label("Type 11 to confirm")
    assert field.get_attribute("inputmode") == "numeric"
    field.fill("10")
    assert go.is_disabled()
    field.fill("11")
    go.click()
    phone.get_by_text("Deleted 11 documents forever.").wait_for()
    assert site["store"].list(trash=True) == []
    assert len(site["store"].list()) == 3


def test_one_document_deleted_forever_asks_without_typing(phone, site):
    site["store"].trash(site["ids"]["Moss"])
    phone.goto(site["base"] + "/trash")
    phone.get_by_role("button", name="Delete forever").first.click()
    sheet = phone.locator(".sheet")
    assert sheet.get_by_label(re.compile("^Type")).count() == 0
    sheet.get_by_role("button", name=re.compile("^Delete 1 document forever")).click()
    phone.wait_for_function("!document.querySelector('.sheet')")
    assert site["store"].list(trash=True) == []


def test_restore_in_the_bin_offers_undo(phone, site):
    for n in ("Bees", "Moss"):
        site["store"].trash(site["ids"][n])
    _select(phone, site["base"], "/trash")
    phone.get_by_label("Pick all shown documents").check()
    phone.locator(".selbar").get_by_role("button", name="Restore").click()  # pinned on the bar
    phone.get_by_text("Restored 2 documents.").wait_for()
    assert site["store"].meta(site["ids"]["Bees"])["in_trash"] is False
    phone.locator(".undo-toast-undo").click()
    phone.wait_for_timeout(600)
    assert site["store"].meta(site["ids"]["Bees"])["in_trash"] is True


def test_a_tag_some_have_cycles_back_to_unchanged(phone, site):
    _select(phone, site["base"])
    _pick(phone, "Bees")
    _run(phone, "Tags")
    phone.get_by_label("Add a tag to all 1").fill("x")
    phone.get_by_label("Add a tag to all 1").press("Enter")
    phone.get_by_role("button", name="Apply to 1 document").click()
    phone.wait_for_function("!document.querySelector('.sheet')")
    phone.get_by_role("button", name="Close notification").click()
    _pick(phone, "Tides")
    _run(phone, "Tags")
    box = phone.locator(".tag-row", has_text="x").locator("input")
    for _ in range(3):  # some -> all -> none -> some
        box.click()
    assert box.evaluate("b => b.indeterminate")
    assert phone.get_by_role("button", name="Apply", exact=True).is_disabled()


def test_download_originals_of_a_pick_is_one_zip_with_its_size_first(phone, site, tmp_path):
    import io
    import zipfile

    audio = tmp_path / "talk.mp3"
    audio.write_bytes(b"\x00audio" * 100)
    site["store"].publish(audio, title="Talk")
    _select(phone, site["base"])
    _pick(phone, "Bees", "Talk")
    _run(phone, "Download originals")
    sheet = phone.locator(".sheet")
    assert "2 documents" in sheet.inner_text() and "2 files" in sheet.inner_text()
    with phone.expect_download() as got:
        sheet.get_by_role("link", name=re.compile(r"^Download \.zip \(")).click()
    z = zipfile.ZipFile(io.BytesIO(open(got.value.path(), "rb").read()))
    assert sorted(z.namelist()) == ["Bees/Bees.md", "Talk/talk.mp3"]


def test_download_originals_over_the_cap_is_refused_naming_the_cap(phone, site, monkeypatch):
    from annals import originals

    monkeypatch.setattr(originals, "MAX_BYTES", 4)
    _select(phone, site["base"])
    _pick(phone, "Bees")
    _run(phone, "Download originals")
    phone.get_by_text(re.compile("over the 4 B limit")).wait_for()
    assert not phone.locator(".sheet").count()
