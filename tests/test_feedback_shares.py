"""Feedback shares: a share whose readers can highlight and comment (annals#176).

The share stays an ordinary share (token, filter, expiry, password, revocation); a
feedback one adds ``<link>/feedback``, which sends a reader on to the annotation viewer,
and its pages load the viewer's in-page agent and may be framed by the viewer.
"""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from annals.feedback import FeedbackSettings, discussion_group, feedback_settings
from annals.share import Shares, make_share
from annals.share_api import mk_share_api
from annals.store import DocStore

VIEWER = "https://viewer.example/annoquest/"
AGENT = VIEWER + "agent.js"


class _Linker:
    """Records what it was asked, answers a link the test can read back."""

    def __init__(self):
        self.calls = []

    def __call__(self, page_url, *, group):
        self.calls.append((page_url, group))
        return f"{VIEWER}?content={page_url}&g={group}"


@pytest.fixture
def world(tmp_path):
    from caplinks import ScryptHasher

    store = DocStore(tmp_path / "data")
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text(
        "<!doctype html><html><head><title>P</title></head>"
        "<body><canvas></canvas><script>let a = {};</script>"
        '<a href="two.html">two</a></body></html>'
    )
    (page / "two.html").write_text("<html><body><p>second</p></body></html>")
    html_doc = store.publish(page, title="Page")
    md = tmp_path / "note.md"
    md.write_text("# Note\n\nSome text to comment on.\n")
    md_doc = store.publish(md, title="Note")
    shares = Shares(store, hasher=ScryptHasher(n=2**4))
    linker = _Linker()
    settings = FeedbackSettings(viewer=VIEWER, agent=AGENT, linker=linker)
    client = TestClient(
        mk_share_api(
            shares=shares,
            thumbnailer=None,
            feedback=settings,
            public_base="https://share.example/s",
        ),
        follow_redirects=False,
    )
    return {
        "client": client,
        "shares": shares,
        "linker": linker,
        "html": html_doc["id"],
        "md": md_doc["id"],
    }


def _agent_in(text):
    return f'<script src="{AGENT}" defer></script>' in text


# -- the record ---------------------------------------------------------------------------


def test_a_feedback_share_records_it_and_names_its_link(world):
    rec = make_share(
        world["shares"], world["md"], base="https://s.example", feedback=True
    )
    assert rec["feedback"] == {"discuss": False}
    assert rec["links"]["feedback"] == rec["url"] + "feedback"
    plain = make_share(world["shares"], world["md"], base="https://s.example")
    assert "feedback" not in plain and "feedback" not in plain["links"]


def test_discuss_is_a_kind_of_feedback(world):
    with pytest.raises(ValueError, match="feedback"):
        make_share(world["shares"], world["md"], discuss=True)


# -- the pages ----------------------------------------------------------------------------


def test_a_feedback_shares_pages_load_the_agent_and_may_be_framed_by_the_viewer(world):
    c = world["client"]
    for ref in (world["html"], world["md"]):
        tok = make_share(world["shares"], ref, feedback=True)["token"]
        r = c.get(f"/{tok}/")
        assert r.status_code == 200
        assert _agent_in(r.text), ref
        csp = r.headers["content-security-policy"]
        assert "frame-ancestors 'self' https://viewer.example" in csp
        assert csp.startswith("sandbox "), "the agent never runs as the share host"
        assert "allow-same-origin" not in csp


def test_the_markdown_page_allows_only_the_agents_script(world):
    tok = make_share(world["shares"], world["md"], feedback=True)["token"]
    csp = world["client"].get(f"/{tok}/").headers["content-security-policy"]
    assert f"script-src {AGENT}" in csp, "that one script, not the viewer's whole site"
    assert "default-src 'none'" in csp


def test_a_followed_page_of_the_share_loads_the_agent_too(world):
    tok = make_share(world["shares"], world["html"], feedback=True)["token"]
    r = world["client"].get(f"/{tok}/raw/{world['html']}/two.html")
    assert r.status_code == 200 and _agent_in(r.text)
    assert (
        "frame-ancestors 'self' https://viewer.example"
        in r.headers["content-security-policy"]
    )


def test_the_owners_page_is_unchanged_by_the_agent(world):
    tok = make_share(world["shares"], world["html"], feedback=True)["token"]
    text = world["client"].get(f"/{tok}/").text
    assert "<script>let a = {};</script>" in text
    assert text.index(AGENT) > text.index("<canvas>")


def test_a_plain_share_has_no_agent_and_no_framing(world):
    c = world["client"]
    for ref in (world["html"], world["md"]):
        tok = make_share(world["shares"], ref)["token"]
        r = c.get(f"/{tok}/")
        assert not _agent_in(r.text)
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


# -- the link to hand over ----------------------------------------------------------------


def test_feedback_sends_the_reader_on_to_the_viewer_with_the_page(world):
    tok = make_share(world["shares"], world["md"], feedback=True)["token"]
    r = world["client"].get(f"/{tok}/feedback")
    assert r.status_code == 303
    page = f"https://share.example/s/{tok}/"
    assert world["linker"].calls == [(page, None)]
    assert r.headers["location"] == f"{VIEWER}?content={page}&g=None"


def test_with_discuss_every_reader_of_the_link_is_in_one_group(world):
    tok = make_share(world["shares"], world["md"], feedback=True, discuss=True)["token"]
    world["client"].get(f"/{tok}/feedback")
    assert world["linker"].calls[-1][1] == discussion_group(tok)
    other = make_share(world["shares"], world["md"], feedback=True, discuss=True)[
        "token"
    ]
    assert discussion_group(other) != discussion_group(tok)


def test_feedback_of_a_plain_share_is_just_its_page(world):
    tok = make_share(world["shares"], world["md"])["token"]
    r = world["client"].get(f"/{tok}/feedback")
    assert r.status_code == 303 and r.headers["location"].endswith(f"/{tok}/")
    assert world["linker"].calls == []


def test_a_revoked_or_expired_feedback_link_goes_nowhere(world):
    tok = make_share(world["shares"], world["md"], feedback=True)["token"]
    world["shares"].revoke(tok)
    r = world["client"].get(f"/{tok}/feedback")
    assert r.status_code == 404 and world["linker"].calls == []


def test_a_feedback_link_has_no_password(world):
    """The viewer frames the page from its own site; a sandboxed page's requests do not
    carry the unlock cookie, so a locked page would never open there."""
    with pytest.raises(ValueError, match="password"):
        make_share(
            world["shares"], world["md"], feedback=True, password="a long password"
        )


def test_the_group_name_does_not_carry_the_link(world):
    tok = make_share(world["shares"], world["md"], feedback=True, discuss=True)["token"]
    g = discussion_group(tok)
    assert tok not in g and len(g) <= 64
    assert set(g) <= set(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"
    )


def test_the_agent_goes_at_the_very_end_never_inside_a_scripts_string():
    from annals.feedback import with_agent

    page = (
        b"<html><body><p>x</p></body></html>"
        b"<script>w.document.write('<p>y</p></body></html>')</script>"
    )
    out = with_agent(page, "<script src=a.js></script>")
    assert out.startswith(page) and out.rstrip().endswith(b"<script src=a.js></script>")


def test_no_viewer_configured_says_so_and_keeps_the_page(world, tmp_path):
    client = TestClient(
        mk_share_api(shares=world["shares"], thumbnailer=None, feedback=None),
        follow_redirects=False,
    )
    tok = make_share(world["shares"], world["md"], feedback=True)["token"]
    r = client.get(f"/{tok}/feedback")
    assert r.status_code == 503 and "without /feedback" in r.text
    assert client.get(f"/{tok}/").status_code == 200


def test_without_a_public_address_a_spoofed_host_mints_nothing(world, monkeypatch):
    monkeypatch.delenv("ANNALS_SHARE_BASE_URL", raising=False)
    client = TestClient(
        mk_share_api(
            shares=world["shares"],
            thumbnailer=None,
            feedback=FeedbackSettings(
                viewer=VIEWER, agent=AGENT, linker=world["linker"]
            ),
            trusted_proxies=("testclient",),
        ),
        follow_redirects=False,
    )
    tok = make_share(world["shares"], world["md"], feedback=True)["token"]
    r = client.get(
        f"/{tok}/feedback",
        headers={"host": "attacker.example", "x-forwarded-proto": "https"},
    )
    assert r.status_code == 503 and world["linker"].calls == []


# -- settings and the real link minter ----------------------------------------------------


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.delenv("ANNALS_FEEDBACK_VIEWER", raising=False)
    assert feedback_settings() is None
    monkeypatch.setenv("ANNALS_FEEDBACK_VIEWER", "https://v.example/aq")
    s = feedback_settings()
    assert (
        s.viewer == "https://v.example/aq/"
        and s.agent == "https://v.example/aq/agent.js"
    )


def test_the_annoquest_linker_mints_a_signed_content_link(tmp_path):
    pytest.importorskip("annoquest_server")
    from annoquest_server.content import load_secret

    from annals.feedback import annoquest_linker

    (tmp_path / "aq").mkdir()
    fresh = annoquest_linker(tmp_path / "aq", viewer=VIEWER)
    assert fresh("https://x/", group=None) is None, "the secret is annoquest's to make"
    assert not (tmp_path / "aq" / "secret").exists()
    load_secret(tmp_path / "aq")
    link = annoquest_linker(tmp_path / "aq", viewer=VIEWER)
    out = link("https://share.example/s/tok/", group=None)
    assert out.startswith(VIEWER) and "content=" in out and "t=" in out
    assert (
        annoquest_linker(tmp_path / "missing", viewer=VIEWER)("https://x/", group=None)
        is None
    )


# -- the two surfaces ---------------------------------------------------------------------


def test_the_cli_prints_the_feedback_link_and_the_page_beside_it(tmp_path, monkeypatch):
    from annals.__main__ import run

    data = tmp_path / "data"
    monkeypatch.setenv("ANNALS_TARGET", str(data))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals")
    monkeypatch.setenv("ANNALS_SHARE_BASE_URL", "https://example.com/shared")
    monkeypatch.delenv("ANNALS_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    md = tmp_path / "n.md"
    md.write_text("# N\n")
    doc = DocStore(data).publish(md, title="N")
    out, err = io.StringIO(), io.StringIO()
    assert run(["share", doc["id"], "--feedback", "--discuss"], out=out, err=err) == 0
    url = out.getvalue().strip()
    assert url.startswith("https://example.com/shared/") and url.endswith("/feedback")
    assert "no comment panel: " + url.removesuffix("feedback") in err.getvalue()
    assert "see each other's comments" in err.getvalue()


def test_the_share_button_makes_a_feedback_share(tmp_path, monkeypatch):
    from annals.api import mk_app
    from annals.auth import no_auth

    monkeypatch.setenv("ANNALS_SHARE_BASE_URL", "https://example.com/shared")
    store = DocStore(tmp_path / "data")
    md = tmp_path / "n.md"
    md.write_text("# N\n")
    doc = store.publish(md, title="N")
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    made = client.post("/annals/api/shares", json={"ref": doc["id"], "feedback": True})
    assert made.status_code == 200, made.text
    assert made.json()["links"]["feedback"].endswith("/feedback")
    listed = client.get("/annals/api/shares").json()["shares"][0]
    assert listed["feedback"] == {"discuss": False}
    assert listed["links"]["feedback"] == made.json()["links"]["feedback"]
    bad = client.post("/annals/api/shares", json={"ref": doc["id"], "feedback": "yes"})
    assert bad.status_code == 422


def test_an_annoquest_without_groups_still_links_a_private_share(tmp_path, monkeypatch):
    pytest.importorskip("annoquest_server")
    import annoquest_server.content as aq
    from annoquest_server.content import load_secret

    from annals.feedback import annoquest_linker

    def old_content_link(secret, url, *, viewer, reader=None, lang=None):
        return f"{viewer}?content={url}"

    monkeypatch.setattr(aq, "content_link", old_content_link)
    (tmp_path / "aq").mkdir()
    load_secret(tmp_path / "aq")
    link = annoquest_linker(tmp_path / "aq", viewer=VIEWER)
    assert (
        link("https://s.example/t/", group=None)
        == f"{VIEWER}?content=https://s.example/t/"
    )
    assert link("https://s.example/t/", group="annals-x") is None, (
        "no 500 for a discussion"
    )


def test_the_link_asks_the_viewer_for_the_pages_agent(tmp_path):
    aq = pytest.importorskip("annoquest_server.content")
    import inspect

    if "agent" not in inspect.signature(aq.content_link).parameters:
        pytest.skip("this annoquest predates the in-page agent")
    from annals.feedback import annoquest_linker

    (tmp_path / "aq").mkdir()
    aq.load_secret(tmp_path / "aq")
    out = annoquest_linker(tmp_path / "aq", viewer=VIEWER)(
        "https://s.example/t/", group=None
    )
    assert "agent=1" in out
