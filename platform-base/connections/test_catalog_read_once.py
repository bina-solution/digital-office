"""The catalog's files are parsed when they change, not at every request (DGO-3520).

    python3 platform-base/connections/test_catalog_read_once.py

On 2026-12-29 every request that touched the catalog, the health check among them, parsed five YAML files anew: 530 ms
of processor. On a loaded machine the service stopped answering and was marked unhealthy. What holds here:
  * twenty reads of the catalog and of the health check parse each file once;
  * a file that changed, or was replaced by another of the same size and time, is read at the next call;
  * what a service may be granted follows its manifest at once: a grant taken out of the file is gone at the next ask,
    and a file that is gone is an error or nothing, never what was kept of it;
  * a caller that writes into what it was given changes nothing for the next one.

Hermetic: its own vault and registry in temporary directories, no network, no docker.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["CONN_DATA_DIR"] = tempfile.mkdtemp(prefix="conn-once-")
os.environ["CONNECTIONS_ROOT_KEY"] = "test-root-key-for-the-read-once-test"
os.environ.pop("CONNECTIONS_ROOT_KEY_OLD", None)
os.environ["DOCKER_HOST"] = "tcp://127.0.0.1:1"
os.environ["DOCKER_SOCK"] = "/nonexistent/test-once-no-docker.sock"
import app  # noqa: E402

app.VAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="conn-once-vault-"), "vault.enc")
app.GENERATED = tempfile.mkdtemp(prefix="conn-once-registry-")

CONSUMERS = os.path.join(app.GENERATED, "connections.consumers.yaml")
PROVIDERS = os.path.join(app.GENERATED, "connections.providers.yaml")
PROBES = os.path.join(app.GENERATED, "connections.probes.json")
PARSED = []
_load = app.yaml.load


def _counted(stream, Loader):
    PARSED.append(stream.name)
    return _load(stream, Loader=Loader)


app.yaml.load = _counted


def put(path, text):
    """As the compiler writes: a new file, moved over the old one."""
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".new", path)


def office():
    put(PROVIDERS, "- {id: shelf_admin, title: Shelf, env: SHELF_PASSWORD, _app: shelf}\n")
    put(CONSUMERS, "- service: shelf\n  requires:\n  - {id: shelf_admin, required: true}\n  - {id: other_key}\n")
    put(PROBES, "{}")
    app._YAML.clear()
    PARSED.clear()


def test_twenty_requests_parse_each_file_once():
    office()
    c = app.app.test_client()
    for _ in range(10):
        assert "shelf_admin" in app.catalog()
        assert c.get("/healthz").status_code == 200
    assert PARSED and len(PARSED) == len(set(PARSED)), PARSED
    assert {PROVIDERS, CONSUMERS} <= set(PARSED), PARSED


def test_a_changed_file_is_read_at_the_next_call():
    office()
    assert app.catalog()["shelf_admin"]["title"] == "Shelf"
    was = os.stat(PROVIDERS)
    put(PROVIDERS, "- {id: shelf_admin, title: Shalf, env: SHELF_PASSWORD, _app: shelf}\n")   # the same size…
    os.utime(PROVIDERS, ns=(was.st_atime_ns, was.st_mtime_ns))                                 # …and the same time
    assert os.stat(PROVIDERS).st_size == was.st_size
    assert app.catalog()["shelf_admin"]["title"] == "Shalf"
    with open(PROVIDERS, "a", encoding="utf-8") as f:                                          # written in its place
        f.write("- {id: shelf_second, title: Second}\n")
    assert "shelf_second" in app.catalog()


def test_a_grant_taken_out_of_the_manifest_is_gone_at_once():
    office()
    assert [r["id"] for r in app.service_requires("shelf")] == ["shelf_admin", "other_key"]
    put(CONSUMERS, "- service: shelf\n  requires:\n  - {id: other_key}\n")
    assert [r["id"] for r in app.service_requires("shelf")] == ["other_key"]
    assert "consumers" not in app.catalog()["shelf_admin"]


def test_a_file_that_is_gone_is_not_answered_from_what_was_kept():
    office()
    assert "shelf_admin" in app.catalog()
    os.remove(PROVIDERS)
    assert "shelf_admin" not in app.catalog()
    try:
        app._yaml_file(PROVIDERS)
        raise AssertionError("a missing file was answered")
    except FileNotFoundError:
        pass


def test_what_a_caller_writes_stays_its_own():
    office()
    put(PROBES, '{"shelf_admin": "http://shelf:1/health"}')
    first = app.catalog()
    assert first["shelf_admin"]["probe"] == {"type": "http", "url": "http://shelf:1/health"}
    first["shelf_admin"]["title"] = "written over"
    app.service_requires("shelf")[0]["id"] = "written over"
    put(PROBES, "{}")
    again = app.catalog()
    assert again["shelf_admin"]["title"] == "Shelf" and "probe" not in again["shelf_admin"], again["shelf_admin"]
    assert app.service_requires("shelf")[0]["id"] == "shelf_admin"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("  ok  ", t.__name__)
    print(f"test_catalog_read_once: {len(tests)} passed")
