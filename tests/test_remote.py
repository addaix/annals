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


def test_ANNALS_API_names_the_api_when_no_layout_is_known(cloud, monkeypatch):
    monkeypatch.setenv(remote.ENV_API, cloud["base"] + "/api")
    assert tools._remote_reader(f"https://elsewhere.example/x/g/{cloud['gid']}").api == cloud["base"] + "/api"


def test_the_api_is_found_behind_a_platform_too():
    seen = []

    def get(url, headers):
        seen.append(url)
        return (200, b'{"ok": true}', {}) if url == "https://h.example/api/annals/health" else (404, b"", {})

    assert remote.api_base("https://h.example/annals/g/x", "t", environ={}, get=get) == "https://h.example/api/annals"
    assert seen == ["https://h.example/api/annals/health"]


def test_no_api_found_says_what_was_tried():
    with pytest.raises(LookupError, match=remote.ENV_API):
        remote.api_base("https://h.example/annals/g/x", "t", environ={}, get=lambda u, h: (404, b"", {}))
