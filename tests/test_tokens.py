"""Read tokens: scoped to one group, GET only, hashed, expiring, never for private documents."""

from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from annals.api import mk_app
from annals.auth import BasicAuth
from annals.store import DocStore
from annals.tokens import MAX_DAYS, ReadTokens, bearer_of

PRIVATE_TEXT = "the private words"


@pytest.fixture
def world(tmp_path):
    store = DocStore(tmp_path / "data")
    a = store.publish(text="# Alpha\n\nalpha words", title="Alpha")["id"]
    b = store.publish(text="# Beta\n\nbeta words", title="Beta")["id"]
    p = store.publish(text=f"# Priv\n\n{PRIVATE_TEXT}", title="Priv", tags=["private"])["id"]
    n = store.publish(text="# NoIdx\n\nnoindex words", title="NoIdx", tags=["NoIndex"])["id"]
    ga = store.make_group("Group A", [a, p, n])["id"]
    gb = store.make_group("Group B", [b, a])["id"]
    return {"store": store, "a": a, "b": b, "p": p, "n": n, "ga": ga, "gb": gb}


@pytest.fixture
def client(world):
    app = mk_app(store=world["store"], authorizer=BasicAuth("owner", "pw"), base_path="/annals")
    return TestClient(app, follow_redirects=False)


def _get(client, path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.get(f"/annals/api{path}", headers=headers)


def test_the_record_holds_a_hash_never_the_token(world):
    tokens = ReadTokens(world["store"])
    token, rec = tokens.create(world["ga"], name="cloud agent")
    secret = token.split(".", 1)[1]
    stored = "".join(p.read_text() for p in (world["store"].target.root / "tokens").glob("*.json"))
    assert secret not in stored and token not in stored and rec["hash"] in stored
    assert all("hash" not in r for r in tokens.list())


def test_expiry_default_and_ceiling(world):
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    tokens = ReadTokens(world["store"], clock=lambda: t0)
    _, rec = tokens.create(world["ga"], name="x")
    assert datetime.fromisoformat(rec["expires"]) == t0 + timedelta(days=14)
    tokens.create(world["ga"], name="x", expires=f"{MAX_DAYS}d")
    for bad in (f"{MAX_DAYS + 1}d", "never", None):
        with pytest.raises(ValueError):
            tokens.create(world["ga"], name="x", expires=bad)
    with pytest.raises(ValueError):
        tokens.create(world["ga"], name="  ")
    with pytest.raises(KeyError):
        tokens.create("20260101-000000-nope-0000", name="x")


def test_verify_refuses_wrong_expired_and_revoked(world):
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    tokens = ReadTokens(world["store"], clock=lambda: now[0])
    token, rec = tokens.create(world["ga"], name="x", expires="1d")
    assert tokens.verify(token)["id"] == rec["id"]
    assert tokens.verify(token[:-1] + ("A" if token[-1] != "A" else "B")) is None
    assert tokens.verify(None) is None and tokens.verify("annt_nope.x") is None
    now[0] += timedelta(days=2)
    assert tokens.verify(token) is None and tokens.list() == []
    assert len(tokens.list(all=True)) == 1
    now[0] -= timedelta(days=2)
    tokens.revoke(token)  # by the token itself
    assert tokens.verify(token) is None


def test_bearer_of():
    assert bearer_of("Bearer annt_a.b") == "annt_a.b" and bearer_of("bearer annt_a.b")
    assert bearer_of("Bearer other") is None and bearer_of("Basic annt_a.b") is None


def test_a_token_reads_its_group_and_only_it(world, client):
    token, _ = ReadTokens(world["store"]).create(world["ga"], name="x")
    got = _get(client, f"/groups/{world['ga']}", token)
    assert got.status_code == 200
    assert {d["title"] for d in got.json()["items"]} == {"Alpha"}  # no private, no noindex
    assert _get(client, f"/docs/{world['a']}", token).status_code == 200
    # a document of another group, a private one, a noindex one: absent, not refused
    assert _get(client, f"/docs/{world['b']}", token).status_code == 404
    assert _get(client, f"/docs/{world['p']}", token).status_code == 404
    assert _get(client, f"/docs/{world['n']}", token).status_code == 404
    assert _get(client, f"/raw/{world['p']}/index.md", token).status_code == 404
    assert _get(client, f"/groups/{world['gb']}", token).status_code == 404
    listing = _get(client, "/docs", token).json()["docs"]
    assert {d["title"] for d in listing} == {"Alpha"}
    assert {g["id"] for g in _get(client, "/groups", token).json()["groups"]} == {world["ga"]}
    assert PRIVATE_TEXT not in _get(client, f"/groups/{world['ga']}/aggregate", token).text
    assert PRIVATE_TEXT not in _get(client, "/docs?q=private", token).text
    assert "source" not in _get(client, f"/docs/{world['a']}", token).json()  # no provenance


def test_a_retag_withdraws_a_document_from_a_token_at_once(world, client):
    token, _ = ReadTokens(world["store"]).create(world["ga"], name="x")
    assert _get(client, f"/docs/{world['a']}", token).status_code == 200
    from annals.catalog import default_tags
    from annals.sources import PUBLISHED, mk_key

    default_tags(world["store"])[mk_key(PUBLISHED, world["a"])] = ["private"]
    assert _get(client, f"/docs/{world['a']}", token).status_code == 404


def test_a_token_is_read_only_and_reaches_the_api_only(world, client):
    token, _ = ReadTokens(world["store"]).create(world["ga"], name="x")
    h = {"Authorization": f"Bearer {token}"}
    for method, path in [
        ("post", "/annals/api/docs"),
        ("delete", f"/annals/api/docs/{world['a']}"),
        ("patch", f"/annals/api/docs/{world['a']}"),
        ("put", f"/annals/api/groups/{world['ga']}"),
    ]:
        assert getattr(client, method)(path, headers=h).status_code == 405, (method, path)
    for path in ("/annals/", "/annals/d/x", "/annals/shared/x/"):
        assert client.get(path, headers=h).status_code == 403
    for path in ("/shares", "/tags", "/sources", "/items", "/trash"):
        assert _get(client, path, token).status_code in (404, 405), path
    assert _get(client, "/docs?trash=true", token).json()["docs"] == []


def test_a_bad_token_is_a_401_and_never_the_login(world, client):
    assert _get(client, "/docs").status_code == 401  # no credentials at all
    assert _get(client, "/docs", "annt_nope.nope").status_code == 401
    token, _ = ReadTokens(world["store"]).create(world["ga"], name="x")
    ReadTokens(world["store"]).revoke(token)
    assert _get(client, "/docs", token).status_code == 401
    owner = client.get("/annals/api/docs", auth=("owner", "pw"))
    assert owner.status_code == 200 and len(owner.json()["docs"]) == 4  # the owner is unchanged


def test_cli_makes_lists_and_revokes(world):
    from annals import tools

    root = str(world["store"].target.root)
    out = tools.token_new(world["ga"], name="agent", target=root)
    assert out["token"].startswith("annt_") and out["group"] == world["ga"]
    listed = tools.tokens(target=root)["tokens"]
    assert [t["name"] for t in listed] == ["agent"] and "hash" not in listed[0]
    assert tools.token_revoke([out["id"]], target=root) == {"revoked": [out["id"]]}
    assert tools.tokens(target=root)["tokens"] == []
    assert tools.EFFECTS["token_new"] == "credential"  # an agent is never offered it
    assert "token_new" not in {f.__name__ for f in tools.tools_with()}


def test_a_combined_document_follows_its_sources(world, client):
    from annals.overview import combined_document

    store = world["store"]
    combined = combined_document(
        store, [store.meta(world["a"]), store.meta(world["p"])], title="Both", group=world["ga"]
    )
    cid = combined["id"] if isinstance(combined, dict) and "id" in combined else combined["doc"]["id"]
    token, _ = ReadTokens(store).create(world["ga"], name="x")
    assert _get(client, f"/docs/{cid}", token).status_code == 404  # one source is private
    assert PRIVATE_TEXT not in _get(client, f"/groups/{world['ga']}/aggregate", token).text
    assert _get(client, f"/docs/{cid}", None).status_code == 401


def test_a_hand_edited_record_is_not_honoured(world):
    import json

    tokens = ReadTokens(world["store"])
    token, rec = tokens.create(world["ga"], name="x")
    path = world["store"].target.root / "tokens" / f"{rec['id']}.json"
    good = json.loads(path.read_text())
    for edit in ({"hash": "é" * 64}, {"expires": "9999-01-01T00:00:00+00:00"}, {"revoked": ""}):
        path.write_text(json.dumps({**good, **edit}))
        assert tokens.verify(token) is None, edit


# -- the owner's tags on a data root that is not on this machine (#214) --


def _elsewhere(root):
    """A data root as an ssh target looks to annals: no path on this machine (the files
    are still read through the target, as over ssh)."""
    from annals.target import LocalTarget

    class Elsewhere(LocalTarget):
        def local_path(self, rel):
            return None if rel in (".", "") else super().local_path(rel)

    return DocStore(Elsewhere(root))


def _owner_tags_file(root, tags):
    import json

    (root / "tags").mkdir(exist_ok=True)
    (root / "tags" / "tags.json").write_text(json.dumps(tags))


@pytest.mark.parametrize("serve", ["mk_app", "mk_api", "mk_token_api"])
def test_a_remote_root_keeps_an_owner_private_tag_from_a_token(world, serve):
    from annals import api
    from annals.sources import PUBLISHED, mk_key

    root = world["store"].target.root
    _owner_tags_file(root, {mk_key(PUBLISHED, world["a"]): ["Private"]})  # the owner's only
    remote = _elsewhere(root)
    if serve == "mk_app":
        app, prefix = api.mk_app(store=remote, authorizer=BasicAuth("o", "pw"), base_path="/annals"), "/annals/api"
    elif serve == "mk_api":
        app, prefix = api.mk_api(store=remote, read_tokens=True), ""
    else:
        app, prefix = api.mk_token_api(store=remote), ""
    client = TestClient(app, follow_redirects=False)
    token, _ = ReadTokens(remote).create(world["gb"], name="x")  # group B holds a and b
    h = {"Authorization": f"Bearer {token}"}
    assert client.get(f"{prefix}/docs/{world['b']}", headers=h).status_code == 200
    assert client.get(f"{prefix}/docs/{world['a']}", headers=h).status_code == 404
    listed = client.get(f"{prefix}/groups/{world['gb']}", headers=h).json()["items"]
    assert {d["title"] for d in listed} == {"Beta"}


def test_a_damaged_tag_file_withholds_everything_from_a_token(world, client, caplog):
    root = world["store"].target.root
    (root / "tags").mkdir(exist_ok=True)
    (root / "tags" / "tags.json").write_text("{damaged")
    token, _ = ReadTokens(world["store"]).create(world["gb"], name="x")
    with caplog.at_level("WARNING", logger="annals.api"):
        assert _get(client, f"/docs/{world['b']}", token).status_code == 404  # refused, never passed
        assert _get(client, f"/groups/{world['gb']}", token).status_code == 404  # nothing in it reachable
        assert _get(client, "/docs", token).json()["docs"] == []
    logged = [r.message for r in caplog.records if "read tokens reach nothing" in r.message]
    assert len(logged) == 1  # once per cause
    assert "share again" not in logged[0]  # #228: a share's advice, not the gate's


def test_tags_reader_reads_once_per_ttl_and_holds_an_error_as_long(tmp_path):
    from annals.share import tags_reader
    from annals.target import LocalTarget

    now = [0.0]
    read = tags_reader(LocalTarget(tmp_path), ttl_s=2.0, clock=lambda: now[0])
    assert read() == {}  # no tag file: no tags
    _owner_tags_file(tmp_path, {"published:x": ["private"]})
    assert read() == {}  # within the ttl: the last read stands
    now[0] = 2.5
    assert read() == {"published:x": ("private",)}
    (tmp_path / "tags" / "tags.json").write_text("{damaged")
    now[0] = 5.0
    with pytest.raises(ValueError, match="owner's tags"):
        read()
    _owner_tags_file(tmp_path, {})
    with pytest.raises(ValueError, match="owner's tags"):  # still refused within the ttl
        read()
    now[0] = 7.5
    assert read() == {}


def test_a_remote_root_s_own_page_tag_keeps_a_document_from_a_token(world):
    """The owner tags a document private on this app's page: the token gate sees that tag
    store too, though on a remote root it is in memory and no tag file is written."""
    from annals.sources import PUBLISHED, mk_key

    remote = _elsewhere(world["store"].target.root)
    app = mk_app(store=remote, authorizer=BasicAuth("o", "pw"), base_path="/annals")
    client = TestClient(app, follow_redirects=False)
    token, _ = ReadTokens(remote).create(world["gb"], name="x")
    h = {"Authorization": f"Bearer {token}"}
    assert client.get(f"/annals/api/docs/{world['a']}", headers=h).status_code == 200
    key = mk_key(PUBLISHED, world["a"])
    tagged = client.patch(f"/annals/api/items/{key}", json={"tags": ["private"]}, auth=("o", "pw"))
    assert tagged.status_code == 200, tagged.text
    assert client.get(f"/annals/api/docs/{world['a']}", headers=h).status_code == 404


def test_the_tags_read_once_are_not_changed_by_a_caller(tmp_path):
    from annals.share import tags_reader
    from annals.target import LocalTarget

    _owner_tags_file(tmp_path, {"published:x": ["private"]})
    read = tags_reader(LocalTarget(tmp_path))
    with pytest.raises(TypeError):
        read()["published:x"] = []


def test_the_tag_lists_read_once_are_read_only_too(tmp_path):
    """#228: the mapping was read-only, the lists in it the cached ones."""
    from annals.share import tags_reader
    from annals.target import LocalTarget

    _owner_tags_file(tmp_path, {"published:x": ["private"]})
    read = tags_reader(LocalTarget(tmp_path))
    with pytest.raises(AttributeError):
        read()["published:x"].append("public")
    assert read()["published:x"] == ("private",)


def test_a_tag_file_failing_with_other_words_each_time_is_logged_once(world, caplog, monkeypatch):
    """#228: the gate compared the message, and ssh's stderr differs between attempts."""
    from annals import share
    from annals.api import _BearerGate

    said = iter(range(100))

    def failing(target):
        raise share.TagFileError(
            f"cannot read the owner's tags: ssh said {next(said)}", kind="RuntimeError"
        )

    monkeypatch.setattr(share, "tags_through", failing)
    gate = _BearerGate(
        None, store=world["store"], api_prefix="", tags={}, title="t", tags_ttl_s=-1
    )
    meta = world["store"].meta(world["b"])
    with caplog.at_level("WARNING", logger="annals.api"):
        assert all(gate._withheld(meta) for _ in range(3))
    logged = [r.message for r in caplog.records if "read tokens reach nothing" in r.message]
    assert len(logged) == 1, logged
    assert "share again" not in logged[0]  # a share's advice, not the gate's
