"""In a real browser: opening a document marks it read, and the list marks and filters the
unread ones (#196)."""

import base64
import json

from annals.store import DocStore

PHONE = {"width": 390, "height": 844}


def _card(page, title):
    return page.locator("a.card", has=page.locator("p.title", has_text=title))


def test_the_list_marks_what_is_unread_and_filters_it(tmp_path, serve, chromium):
    store = DocStore(tmp_path / "data")
    old = store.publish(text="# Old\n\nolder report", title="Old", filename="old.md")
    meta = store.target.root / "docs" / old["id"] / "meta.json"  # published long before
    meta.write_text(
        meta.read_text().replace(old["created"], "2020-01-01T00:00:00+00:00")
    )
    seen = store.publish(text="# Seen\n\nread it", title="Seen", filename="seen.md")
    base = serve(store)
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    page = ctx.new_page()
    try:
        page.goto(f"{base}/")
        _card(page, "Seen").wait_for()
        assert (
            page.locator(".tag.unread").count() == 0
        )  # nothing recorded yet: nothing is unread
        _card(page, "Seen").click()
        page.get_by_text("read it", exact=True).wait_for()
        # opened after the first open was recorded: a new one is unread, the older one is not
        opened = store.target.root / "opened" / "owner.json"
        rec = json.loads(opened.read_text())
        assert list(rec) == [seen["id"]]
        # as if that open were a while ago (a test runs within one second of the clock)
        rec[seen["id"]].update(
            first="2021-01-01T00:00:00+00:00", last="2021-01-01T00:00:00+00:00"
        )
        opened.write_text(json.dumps(rec))
        fresh = store.publish(
            text="# Fresh\n\nnew report", title="Fresh", filename="fresh.md"
        )
        page.goto(f"{base}/")
        _card(page, "Fresh").wait_for()
        assert _card(page, "Fresh").locator(".tag.unread").inner_text() == "unread"
        assert _card(page, "Seen").locator(".tag.unread").count() == 0
        assert _card(page, "Old").locator(".tag.unread").count() == 0
        # a new version of the one read: changed since read
        store.publish(
            text="# Seen\n\nread it, then changed",
            title="Seen",
            filename="seen.md",
            replace=seen["id"],
        )
        page.goto(f"{base}/?read=unread")
        _card(page, "Fresh").wait_for()
        titles = page.locator("a.card p.title").all_inner_texts()
        assert sorted(titles) == ["Fresh", "Seen"]
        assert (
            _card(page, "Seen").locator(".tag.unread").inner_text()
            == "changed since read"
        )
        # opening it from the list makes it read again
        _card(page, "Fresh").click()
        page.get_by_text("new report", exact=True).wait_for()
        page.go_back()
        _card(page, "Seen").wait_for()
        assert _card(page, "Fresh").count() == 0  # filtered out now: read
        assert old["id"] not in json.loads(opened.read_text())
        # the bin: never unread, and no Read filter
        binned = store.publish(
            text="# Binned\n\nunread, then binned", title="Binned", filename="binned.md"
        )
        store.trash(binned["id"])
        page.goto(f"{base}/trash")
        _card(page, "Binned").wait_for()
        assert page.locator(".tag.unread").count() == 0
        assert page.get_by_role("button", name="Read", exact=True).count() == 0
    finally:
        ctx.close()


def test_a_version_that_arrives_late_is_changed_since_read(tmp_path, serve, chromium):
    """#220: a version published elsewhere before the reader's open, pulled here after it
    (an outbox, a clock behind), still reads as changed since read."""
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# Plan\n\nfirst draft", title="Plan", filename="plan.md")
    base = serve(store)
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    page = ctx.new_page()
    try:
        page.goto(f"{base}/d/{doc['id']}")
        page.get_by_text("first draft", exact=True).wait_for()
        opened = store.target.root / "opened" / "owner.json"
        rec = json.loads(opened.read_text())
        rec[doc["id"]].update(
            first="2021-01-01T00:00:00+00:00", last="2021-01-01T00:00:00+00:00"
        )
        opened.write_text(json.dumps(rec))
        new = store.publish(
            text="# Plan\n\nsecond draft", title="Plan", filename="plan.md", replace=doc["id"]
        )
        # published before that open, elsewhere: it arrives only now
        meta = store.target.root / "docs" / doc["id"] / "meta.json"
        made = json.loads(meta.read_text())
        assert made["version"] == 2 and made["applied"] >= new["created"]
        meta.write_text(json.dumps({**made, "updated": "2020-06-01T00:00:00+00:00"}))
        page.goto(f"{base}/")
        _card(page, "Plan").wait_for()
        assert (
            _card(page, "Plan").locator(".tag.unread").inner_text()
            == "changed since read"
        )
    finally:
        ctx.close()


def test_another_file_of_the_same_document_is_not_another_open(
    tmp_path, serve, chromium
):
    """#220: the page drawn again for the same document (another of its files) counts one
    open; leaving it and coming back counts another."""
    folder = tmp_path / "Notes"
    folder.mkdir()
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    for name in ("a.png", "b.png"):
        (folder / name).write_bytes(png)
    store = DocStore(tmp_path / "data")
    doc = store.publish(folder, title="Notes")
    base = serve(store)
    ctx = chromium.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    posted = []
    page.on(
        "request",
        lambda r: (
            posted.append(r.url) if r.method == "POST" and "/opened/" in r.url else None
        ),
    )
    try:
        page.goto(f"{base}/d/{doc['id']}?f=a.png")
        page.locator("[data-step=next]:not([disabled])").click()
        page.wait_for_url("**f=b.png")
        page.locator("[data-step=prev]:not([disabled])").wait_for()
        page.wait_for_timeout(300)  # long enough for an open to be posted, were one sent
        assert len(posted) == 1
        page.locator("[data-step=prev]:not([disabled])").click()
        page.wait_for_url("**f=a.png")
        page.locator("[data-step=next]:not([disabled])").wait_for()
        page.wait_for_timeout(300)
        assert len(posted) == 1  # still the same document
        page.goto(f"{base}/")
        _card(page, "Notes").click()
        page.locator(".doc-head").wait_for()
        page.wait_for_timeout(300)
        assert len(posted) == 2  # left and came back: another open
    finally:
        ctx.close()


def test_an_older_version_and_the_bin_leave_changed_since_read_alone(
    tmp_path, serve, chromium
):
    """The two nits of #219's first review, in a real browser: viewing an older version of a
    document read and then changed does not clear "changed since read", and the bin never
    shows a read state."""
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# Plan\n\nfirst draft", title="Plan", filename="plan.md")
    base = serve(store)
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    page = ctx.new_page()
    posted = []
    page.on(
        "request",
        lambda r: (
            posted.append(r.url) if r.method == "POST" and "/opened/" in r.url else None
        ),
    )
    try:
        page.goto(f"{base}/d/{doc['id']}")
        page.get_by_text("first draft", exact=True).wait_for()
        opened = store.target.root / "opened" / "owner.json"
        rec = json.loads(opened.read_text())
        rec[doc["id"]].update(
            first="2021-01-01T00:00:00+00:00", last="2021-01-01T00:00:00+00:00"
        )
        opened.write_text(json.dumps(rec))
        store.publish(
            text="# Plan\n\nsecond draft",
            title="Plan",
            filename="plan.md",
            replace=doc["id"],
        )
        # the older version, as its history links it
        posted.clear()
        page.goto(f"{base}/d/{doc['id']}@1")
        page.get_by_text("first draft", exact=True).wait_for()
        # long enough for an open to be posted, were one sent
        page.wait_for_timeout(500)
        assert posted == []  # the page sends none for an older version
        assert (
            json.loads(opened.read_text())[doc["id"]]["last"]
            == "2021-01-01T00:00:00+00:00"
        )
        page.goto(f"{base}/")
        _card(page, "Plan").wait_for()
        assert (
            _card(page, "Plan").locator(".tag.unread").inner_text()
            == "changed since read"
        )
        store.trash(doc["id"])
        page.goto(f"{base}/trash")
        _card(page, "Plan").wait_for()
        assert (
            page.locator(".tag.unread").count() == 0
        )  # changed since read, but in the bin
    finally:
        ctx.close()


def test_a_new_version_drawn_in_its_place_counts_as_read(tmp_path, serve, chromium):
    """A version that arrives while the document is on the screen is seen when another of
    its files is opened: the list must not call it changed since read."""
    folder = tmp_path / "Notes"
    folder.mkdir()
    for name in ("a.md", "b.md"):
        (folder / name).write_text(f"# {name}\n\nfirst words")
    store = DocStore(tmp_path / "data")
    doc = store.publish(folder, title="Notes")
    base = serve(store)
    ctx = chromium.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(f"{base}/d/{doc['id']}?f=a.md")
        page.get_by_text("first words", exact=True).wait_for()
        page.wait_for_timeout(1100)  # the clock of an open counts whole seconds
        for name in ("a.md", "b.md"):
            (folder / name).write_text(f"# {name}\n\nsecond words")
        store.publish(folder, title="Notes", replace=doc["id"])
        page.locator("[data-step=next]:not([disabled])").click()
        page.get_by_text("second words", exact=True).wait_for()
        page.wait_for_timeout(300)
        page.goto(f"{base}/")
        _card(page, "Notes").wait_for()
        assert _card(page, "Notes").locator(".tag.unread").count() == 0
    finally:
        ctx.close()
