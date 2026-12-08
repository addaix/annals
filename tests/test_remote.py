"""Reading by link over HTTPS with a read token: what a cloud session with no store can do (#59)."""

import threading
import time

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
    monkeypatch.setenv(remote.ENV_API, world["base"] + "/api")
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



GID = "20261119-075018-group-ab12"


def test_the_token_is_never_sent_to_another_host(cloud):
    """A link a document contains, on a host that is not the API's, gets no token."""
    assert tools._remote_reader(f"https://evil.example/annals/g/{GID}") is None


def test_the_token_goes_to_the_api_whatever_path_the_link_has(cloud):
    """Another app's path on the same host is never asked: the link only names the group."""
    reader = tools._remote_reader(f"{remote.origin_of(cloud['base'])}/otherapp/x/g/{cloud['gid']}")
    assert reader.api == cloud["base"] + "/api"


def test_a_token_without_its_api_sends_nothing_and_says_how(cloud, monkeypatch):
    monkeypatch.delenv(remote.ENV_API)
    with pytest.raises(PermissionError, match=remote.ENV_API):
        tools._remote_reader(f"{cloud['base']}/g/{cloud['gid']}")


def test_a_token_goes_over_https_only():
    env = {remote.ENV_TOKEN: "t", remote.ENV_API: "http://h.example/api/annals"}
    with pytest.raises(PermissionError, match="https only"):
        remote.reader_for(f"http://h.example/annals/g/{GID}", environ=env, get=lambda *a: (200, b"", {}))


def test_the_api_address_is_never_guessed(tmp_path, monkeypatch):
    from annals.config import Settings

    assert Settings(target="x", base_url="https://h.example/annals").api_url == ""
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "c.toml"))
    store = DocStore(tmp_path / "data")
    gid = store.make_group("G", [store.publish(text="x", title="X")["id"]])["id"]
    out = tools.token_new(gid, name="agent", target=str(tmp_path / "data"))
    assert out["api"] is None and "--api-url" in out["use"]


def test_a_new_named_target_never_inherits_the_defaults_api(tmp_path, monkeypatch):
    from annals.config import load_settings

    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "c.toml"))
    for var in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    tools.configure(target=str(tmp_path / "a"), base_url="https://a.example/annals", api_url="https://a.example/api/annals_read")
    tools.configure(to="other", target=str(tmp_path / "b"), base_url="https://b.example/annals")
    assert load_settings().api_url == "https://a.example/api/annals_read"
    assert load_settings(to="other").api_url == ""
    tools.configure(to="other", api_url="https://b.example/annals/api")
    assert load_settings(to="other").api_url == "https://b.example/annals/api"


def test_the_old_origin_variable_is_named_in_the_refusal():
    env = {remote.ENV_TOKEN: "t", "ANNALS_TOKEN_ORIGIN": "https://h.example"}
    with pytest.raises(PermissionError, match="no longer read"):
        remote.reader_for(f"https://h.example/annals/g/{GID}", environ=env)


def test_a_default_port_is_the_same_host():
    env = {remote.ENV_TOKEN: "t", remote.ENV_API: "https://h.example:443/api/annals"}
    assert remote.reader_for(f"https://H.example/annals/g/{GID}", environ=env).api == "https://h.example:443/api/annals"


def test_token_new_prints_where_the_token_goes(tmp_path, monkeypatch):
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "c.toml"))
    (tmp_path / "c.toml").write_text(
        f'target = "{tmp_path / "data"}"\nbase_url = "https://h.example/annals"\napi_url = "https://h.example/api/annals"\n'
    )
    store = DocStore(tmp_path / "data")
    gid = store.make_group("G", [store.publish(text="x", title="X")["id"]])["id"]
    out = tools.token_new(gid, name="agent")
    assert out["api"] == "https://h.example/api/annals"
    assert "ANNALS_API=https://h.example/api/annals" in out["use"] and out["token"] not in out["use"]


# --- annals mounted by a host behind its own login (the platform layout) ---------------


def _serve_asgi(app) -> int:
    import socket

    uvicorn = pytest.importorskip("uvicorn")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    return port


def _host(api, *, let_tokens_through: bool):
    """A host app: its own login (a 401 without a cookie) in front of annals at /api/annals."""
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount

    host = Starlette(routes=[Mount("/api/annals", app=api)])

    async def login(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            bearer = headers.get(b"authorization", b"").startswith(b"Bearer annt_")
            if b"cookie" not in headers and not (let_tokens_through and bearer):
                await JSONResponse({"detail": "Not authenticated", "auth": "user"}, 401)(scope, receive, send)
                return
        await host(scope, receive, send)

    return login


@pytest.fixture(scope="module")
def mounted(tmp_path_factory):
    from annals.api import mk_api

    store = DocStore(tmp_path_factory.mktemp("mounted") / "data")
    a = store.publish(text="# Alpha\n\nalpha words", title="Alpha")["id"]
    b = store.publish(text="# Beta\n\nbeta words", title="Beta")["id"]
    gid = store.make_group("Group M", [a])["id"]
    token, _ = ReadTokens(store).create(gid, name="cloud-agent")
    api = mk_api(store=store, read_tokens=True, thumbnailer=None, listening=None, highlights=None, prefs=None, links=[])
    open_port = _serve_asgi(_host(api, let_tokens_through=True))
    shut_port = _serve_asgi(_host(api, let_tokens_through=False))
    return {"a": a, "b": b, "gid": gid, "token": token, "open": open_port, "shut": shut_port}


def _env(m, port, token=None):
    return {remote.ENV_TOKEN: token or m["token"], remote.ENV_API: f"http://127.0.0.1:{port}/api/annals"}


def test_a_mounted_annals_honours_a_token_its_host_lets_through(mounted):
    m = mounted
    link = f"http://127.0.0.1:{m['open']}/annals/g/{m['gid']}"
    reader = remote.reader_for(link, environ=_env(m, m["open"]))
    assert remote.show(reader, link)["title"] == "Group M"
    assert "alpha words" in remote.aggregate(reader, link)
    with pytest.raises(LookupError):  # the token reads its group only
        remote.show(reader, f"http://127.0.0.1:{m['open']}/annals/d/{m['b']}")


def test_a_bad_token_is_annals_refusal(mounted):
    m = mounted
    link = f"http://127.0.0.1:{m['open']}/annals/g/{m['gid']}"
    reader = remote.reader_for(link, environ=_env(m, m["open"], token="annt_not-a-real-token"))
    with pytest.raises(PermissionError, match="new one"):
        remote.show(reader, link)


def test_a_hosts_login_is_not_taken_for_a_refused_token(mounted):
    m = mounted
    link = f"http://127.0.0.1:{m['shut']}/annals/g/{m['gid']}"
    reader = remote.reader_for(link, environ=_env(m, m["shut"]))
    with pytest.raises(PermissionError, match="login before annals"):
        remote.show(reader, link)


@pytest.mark.parametrize(
    "headers",
    [
        [("authorization", "Basic x"), ("authorization", "Bearer annt_x.y")],
        [("authorization", "Bearer\tannt_x.y")],
        [("authorization", "bearer  annt_")],
        [("authorization", "Token annt_x.y")],
    ],
)
def test_credentials_a_host_may_let_through_never_reach_the_owner(tmp_path, headers):
    """A host lets a request past its login on a looser reading of the header than annals'."""
    from starlette.testclient import TestClient

    from annals.api import mk_api

    store = DocStore(tmp_path / "data")
    store.publish(text="x", title="X")
    gated = TestClient(mk_api(store=store, read_tokens=True, thumbnailer=None, listening=None, highlights=None, prefs=None, links=[]))
    r = gated.get("/docs", headers=headers)
    assert r.status_code == 401 and r.json()["detail"] == remote.TOKEN_REFUSED


def test_mk_api_without_read_tokens_ignores_them(tmp_path):
    from starlette.testclient import TestClient

    from annals.api import mk_api

    store = DocStore(tmp_path / "data")
    gid = store.make_group("G", [store.publish(text="x", title="X")["id"]])["id"]
    token, _ = ReadTokens(store).create(gid, name="a")
    client = TestClient(mk_api(store=store, thumbnailer=None, listening=None, highlights=None, prefs=None, links=[]))
    # no gate: the host's login is what guards it, and the API answers as the owner
    assert client.get("/docs", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    gated = TestClient(mk_api(store=store, read_tokens=True, thumbnailer=None, listening=None, highlights=None, prefs=None, links=[]))
    assert gated.get("/sources", headers={"Authorization": f"Bearer {token}"}).status_code == 404
    assert gated.get(f"/groups/{gid}", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert gated.get("/docs").status_code == 200  # no token: the owner's API, behind the host's login


def test_a_room_takes_no_read_tokens(tmp_path):
    from annals.api import mk_api

    with pytest.raises(ValueError, match="room"):
        mk_api(store=DocStore(tmp_path / "data"), room=True, read_tokens=True)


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


def test_a_tokens_only_api_never_answers_as_the_owner(tmp_path):
    from starlette.testclient import TestClient

    from annals.api import mk_token_api

    store = DocStore(tmp_path / "data")
    a = store.publish(text="# A\n\nin the group", title="A")["id"]
    b = store.publish(text="# B\n\nnot in it", title="B")["id"]
    gid = store.make_group("G", [a])["id"]
    token, _ = ReadTokens(store).create(gid, name="agent")
    client = TestClient(mk_token_api(store=store))
    auth = {"Authorization": f"Bearer {token}"}
    for path in ("/docs", "/sources", f"/docs/{b}", "/health", f"/groups/{gid}"):
        assert client.get(path).status_code == 401, path  # no token: nothing at all
    assert client.get(f"/groups/{gid}", headers=auth).json()["title"] == "G"
    assert client.get(f"/docs/{b}", headers=auth).status_code in (403, 404)
    assert client.get("/sources", headers=auth).status_code == 404
    assert client.post(f"/docs/{a}/trash", headers=auth).status_code in (403, 405)
    bad = client.get(f"/groups/{gid}", headers={"Authorization": "Bearer annt_nope"})
    assert bad.status_code == 401 and bad.json()["detail"] == remote.TOKEN_REFUSED
