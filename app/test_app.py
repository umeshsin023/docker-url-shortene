import fakeredis
import pytest

from app import MemoryStore, RedisStore, create_app, is_valid_url


@pytest.fixture(params=["memory", "redis"])
def client(request):
    """Every test runs against both storage backends."""
    if request.param == "memory":
        store = MemoryStore()
    else:
        store = RedisStore(fakeredis.FakeRedis(decode_responses=True))
    app = create_app(store=store)
    app.config["TESTING"] = True
    return app.test_client()


def shorten(client, url="https://example.com/some/long/path"):
    response = client.post("/shorten", json={"url": url})
    assert response.status_code == 201
    return response.get_json()


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_ready(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ready"}


def test_ready_returns_503_when_storage_is_down():
    class BrokenStore(MemoryStore):
        def ping(self):
            raise ConnectionError("redis is down")

    client = create_app(store=BrokenStore()).test_client()
    assert client.get("/ready").status_code == 503
    # Liveness must not depend on storage, otherwise Kubernetes restarts the pod for nothing
    assert client.get("/health").status_code == 200


def test_shorten_returns_code_and_short_url(client):
    data = shorten(client)
    assert len(data["code"]) == 6
    assert data["url"] == "https://example.com/some/long/path"
    assert data["short_url"].endswith("/" + data["code"])


def test_short_link_redirects(client):
    data = shorten(client, "https://example.com/target")
    response = client.get(f"/{data['code']}")
    assert response.status_code == 302
    assert response.headers["Location"] == "https://example.com/target"


def test_clicks_are_counted(client):
    data = shorten(client)
    for _ in range(3):
        client.get(f"/{data['code']}")
    stats = client.get(f"/stats/{data['code']}").get_json()
    assert stats["clicks"] == 3
    assert stats["url"] == data["url"]
    assert stats["created_at"]


def test_unknown_code_returns_404(client):
    assert client.get("/abc123").status_code == 404
    assert client.get("/stats/abc123").status_code == 404


def test_malformed_code_returns_404(client):
    assert client.get("/a").status_code == 404
    assert client.get("/stats/not-a-valid-code").status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"url": ""},
        {"url": 5},
        {"url": "not a url"},
        {"url": "ftp://example.com/file"},
        {"url": "javascript:alert(1)"},
        {"url": "http://"},
        {"url": "https://example.com/" + "a" * 2100},
    ],
)
def test_shorten_rejects_bad_input(client, payload):
    assert client.post("/shorten", json=payload).status_code == 400


def test_shorten_rejects_non_json_body(client):
    assert client.post("/shorten", data="hello").status_code == 400


def test_base_url_env_overrides_host(client, monkeypatch):
    monkeypatch.setenv("BASE_URL", "https://sho.rt/")
    data = shorten(client)
    assert data["short_url"] == f"https://sho.rt/{data['code']}"


def test_codes_are_unique(client):
    codes = {shorten(client)["code"] for _ in range(50)}
    assert len(codes) == 50


@pytest.mark.parametrize(
    "value,expected",
    [
        ("https://example.com", True),
        ("http://localhost:8080/path?x=1", True),
        ("ftp://example.com", False),
        ("example.com", False),
        (None, False),
    ],
)
def test_is_valid_url(value, expected):
    assert is_valid_url(value) is expected
