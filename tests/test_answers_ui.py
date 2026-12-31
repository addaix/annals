"""In a real browser: a published page sends its answer through the page around it, with the
snippet that the ``annals-publish`` skill gives to page authors."""

import re
from pathlib import Path

import annals
from annals import tools
from annals.store import DocStore

SKILL = Path(annals.__file__).parent / "data/skills/annals-publish/SKILL.md"


def _page():
    """A page with the skill's own snippet, so the text agents copy is the text tested."""
    snippet = re.search(r"```js\n(function sendAnswer.*?)```", SKILL.read_text(), re.S)[
        1
    ]
    return (
        "<!doctype html><title>Speed test</title><button>Run</button><p id=said></p><script>"
        + snippet
        + "document.querySelector('button').onclick = function () {"
        "sendAnswer('60 frames a second', 'Speed test').then(function (ok) {"
        "document.getElementById('said').textContent = ok ? 'Sent, thank you' : 'Not sent'; }); };"
        "</script>"
    )


def _run(where):
    where.get_by_role("button", name="Run").click()
    said = where.locator("#said")
    said.get_by_text("ent").wait_for(timeout=15000)
    return said.inner_text()


def test_a_page_sends_its_answer_and_is_told(tmp_path, serve, chromium):
    store = DocStore(tmp_path / "data")
    doc = store.publish(text=_page(), title="Speed test", filename="test.html")
    page = chromium.new_page()
    try:
        page.goto(f"{serve(store)}/d/{doc['id']}")
        assert _run(page.frame_locator("iframe.frame")) == "Sent, thank you"
        page.locator(".toast.show", has_text="sent its answer").wait_for()
    finally:
        page.close()
    got = tools.answers(
        doc["id"], target=str(store.target.root), base_url="https://h/a"
    )
    assert [(a["about"], a["text"]) for a in got["answers"]] == [
        ("Speed test", "60 frames a second")
    ]
    assert got["answers"][0]["version"] == 1


def test_a_page_that_never_stops_sending_is_stopped(tmp_path, serve, chromium):
    store = DocStore(tmp_path / "data")
    flood = """<!doctype html><title>Flood</title><p id=n></p><script>
      var n = 0, no = 0; function go() { parent.postMessage({annals: "answer", id: "k" + n, text: "x"}, "*"); }
      addEventListener("message", function (e) { if (e.data.annals !== "answer-kept") return;
        if (!e.data.ok) no++; n++; document.getElementById("n").textContent = n + " " + no; if (n < 60) go(); }); go();</script>"""
    doc = store.publish(text=flood, title="Flood", filename="flood.html")
    page = chromium.new_page()
    try:
        page.goto(f"{serve(store)}/d/{doc['id']}")
        said = page.frame_locator("iframe.frame").locator("#n")
        said.get_by_text("60 40", exact=True).wait_for(timeout=15000)
    finally:
        page.close()
    got = tools.answers(
        doc["id"], target=str(store.target.root), base_url="https://h/a"
    )
    assert got["total"] == 20


def test_a_page_is_told_when_it_was_not_kept(tmp_path, serve, chromium):
    store = DocStore(tmp_path / "data")
    doc = store.publish(text=_page(), title="Speed test", filename="test.html")
    base = serve(store, answers=None)
    page = chromium.new_page()
    try:
        page.goto(f"{base}/d/{doc['id']}")
        assert _run(page.frame_locator("iframe.frame")) == "Not sent"
        page.goto(
            f"{base}/api/raw/{doc['id']}/test.html"
        )  # opened full page: no annals around it
        assert _run(page) == "Not sent"
    finally:
        page.close()
    assert not (store.target.root / "answers").exists()
