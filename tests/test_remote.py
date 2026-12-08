"""Reading by link over HTTPS with a read token: what a cloud session with no store can do (#59)."""

import pytest

from annals import remote, tools
from annals.store import DocStore
from annals.tokens import ReadTokens


@pytest.fixture(scope="module")
def world(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("remote") / "data")
    a = store.publish(text="# Alpha\n\nalpha words", title="Alpha")["id"]
    b = store.publish(text="# Beta\n\nbeta words", title="Beta")["id"]
    song = store.publish(text="not text", title="Song", filename="song.mp3")["id"]
    gid = store.make_group("Group A", [a, song])["id"]
    token, _ = ReadTokens(store).create(gid, name="cloud-agent")
    base = serve(store)
    return {"base": base, "a": a, "b": b, "gid": gid, "token": token}


@pytest.fixture
def cloud(monkeypatch, tmp_path, world):
    """A machine with no annals config and the token in its environment."""
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "none.toml"))
    for var in ("ANNALS_TARGET", "ANNALS_BASE_URL", remote.ENV_API):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv(remote.ENV_TOKEN, world["token"])
    monkeypatch.setenv(remote.ENV_ORIGIN, remote.origin_of(world["base"]))
    return world


def test_a_group_link_is_shown_and_aggregated(cloud, capsys):
    link = f"{cloud['base']}/g/{cloud['gid']}"
    shown = tools.show(link)
    assert shown["title"] == "Group A" and shown["url"] == link
    text = tools.aggregate(link)
    assert "alpha words" in text
    assert "song.mp3" in capsys.readouterr().err  # what the server left out, and why


def test_a_document_of_the_group_is_read_and_its_file_saved(cloud, tmp_path):
    link = f"{cloud['base']}/d/{cloud['a']}"
    assert tools.show(link)["title"] == "Alpha"
    assert "alpha words" in tools.aggregate(link)
    out = tmp_path / "alpha.md"
    meta = tools.show(link)
    saved = tools.show(link, file=meta["files"][0], output=str(out))
    assert saved["bytes"] > 0 and "alpha words" in out.read_text()
    html = tmp_path / "a.html"
    assert tools.aggregate(link, format="html", output=str(html))["bytes"] > 0


def test_a_document_outside_the_group_is_not_readable(cloud):
    with pytest.raises(LookupError, match="one group"):
        tools.show(f"{cloud['base']}/d/{cloud['b']}")


def test_a_wrong_token_says_so(cloud, monkeypatch):
    monkeypatch.setenv(remote.ENV_TOKEN, "annt_not-a-real-token")
    with pytest.raises(PermissionError, match="new one"):
        tools.show(f"{cloud['base']}/g/{cloud['gid']}")


def test_the_server_options_only(cloud):
    with pytest.raises(ValueError, match="not offered"):
        tools.aggregate(f"{cloud['base']}/g/{cloud['gid']}", no_toc=True)


def test_without_a_token_nothing_goes_over_https(cloud, monkeypatch):
    monkeypatch.delenv(remote.ENV_TOKEN)
    assert tools._remote_reader(f"{cloud['base']}/g/{cloud['gid']}") is None


def test_an_explicit_place_or_a_bare_id_is_never_remote(cloud):
    assert tools._remote_reader(cloud["gid"]) is None
    assert tools._remote_reader(f"{cloud['base']}/g/{cloud['gid']}", to="team") is None




GID = "20261119-075018-group-ab12"


def test_ANNALS_API_names_the_api_and_the_origin(cloud, monkeypatch):
    monkeypatch.delenv(remote.ENV_ORIGIN)
    monkeypatch.setenv(remote.ENV_API, cloud["base"] + "/api")
    reader = tools._remote_reader(f"{cloud['base']}/g/{cloud['gid']}")
    assert reader.api == cloud["base"] + "/api"


def test_the_token_is_never_sent_to_another_host(cloud):
    """A link a document contains, on a host that is not the token's, gets no token."""
    assert tools._remote_reader(f"https://evil.example/annals/g/{GID}") is None


def test_a_token_without_its_origin_sends_nothing_and_says_how(cloud, monkeypatch):
    monkeypatch.delenv(remote.ENV_ORIGIN)
    with pytest.raises(PermissionError, match=remote.ENV_ORIGIN):
        tools._remote_reader(f"{cloud['base']}/g/{cloud['gid']}")


def test_a_token_goes_over_https_only():
    env = {remote.ENV_TOKEN: "t", remote.ENV_ORIGIN: "http://h.example"}
    with pytest.raises(PermissionError, match="https only"):
        remote.reader_for(f"http://h.example/annals/g/{GID}", environ=env, get=lambda *a: (200, b"", {}))


def test_a_redirect_is_not_followed():
    """urllib would carry the Authorization header to wherever a redirect points."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    heard = []

    class Other(BaseHTTPRequestHandler):
        def do_GET(self):
            heard.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    other = HTTPServer(("127.0.0.1", 0), Other)

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{other.server_port}/stolen")
            self.end_headers()

        def log_message(self, *a):
            pass

    first = HTTPServer(("127.0.0.1", 0), Redirect)
    for s in (other, first):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        status, _, _ = remote._urllib_get(
            f"http://127.0.0.1:{first.server_port}/x", {"Authorization": "Bearer annt_secret"}
        )
        assert status == 302 and heard == []  # the other server never heard of it
    finally:
        for s in (other, first):
            s.shutdown()


def test_the_api_is_found_behind_a_platform_too():
    seen = []

    def get(url, headers, timeout):
        seen.append(url)
        if url == "https://h.example/api/annals/health":
            return 200, b'{"ok": true, "app": "annals", "room": true}', {}
        return 404, b"", {}

    assert remote.api_base(f"https://h.example/annals/g/{GID}", "t", environ={}, get=get) == "https://h.example/api/annals"
    assert seen == ["https://h.example/api/annals/health"]


def test_another_apps_health_is_not_taken_for_annals():
    def get(url, headers, timeout):
        return 200, b'{"ok": true}', {}

    with pytest.raises(LookupError, match=remote.ENV_API):
        remote.api_base(f"https://h.example/annals/g/{GID}", "t", environ={}, get=get)


@pytest.mark.parametrize(
    "link",
    [
        "https://h.example/annals/g/..",
        "https://h.example/annals/d/a%2Fb",
        "https://h.example/annals/d/20261119-075018-a-4a58/extra",
    ],
)
def test_a_link_that_names_no_document_is_refused(link):
    with pytest.raises(ValueError):
        remote.parse_link(link)


def test_a_file_path_out_of_the_document_is_refused():
    reader = remote.RemoteReader("https://h.example/api", "t", get=lambda *a: (200, b"x", {}))
    with pytest.raises(ValueError):
        reader.file(GID, "../../groups/x/aggregate")
