"""URL shortener: a small Flask service backed by Redis.

When the REDIS_URL environment variable is set, links are stored in Redis.
Without it an in-memory store is used, so the app can run locally and in tests
with nothing else installed.
"""
import os
import re
import secrets
import string
from datetime import datetime, timezone
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, request

ALPHABET = string.ascii_letters + string.digits
CODE_LENGTH = 6
CODE_RE = re.compile(r"[A-Za-z0-9]{6}")
MAX_URL_LENGTH = 2048


def new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def now():
    return datetime.now(timezone.utc).isoformat()


def is_valid_url(value):
    """Only absolute http(s) URLs are accepted."""
    if not isinstance(value, str) or not value or len(value) > MAX_URL_LENGTH:
        return False
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


class MemoryStore:
    """In-memory storage for local development and tests."""

    def __init__(self):
        self._links = {}

    def create(self, url):
        code = new_code()
        while code in self._links:
            code = new_code()
        self._links[code] = {"url": url, "clicks": 0, "created_at": now()}
        return code

    def resolve(self, code):
        link = self._links.get(code)
        if link is None:
            return None
        link["clicks"] += 1
        return link["url"]

    def stats(self, code):
        link = self._links.get(code)
        if link is None:
            return None
        return {"code": code, **link}

    def ping(self):
        return True


class RedisStore:
    """Redis storage used in Docker Compose and Kubernetes."""

    def __init__(self, client):
        self._r = client

    @classmethod
    def from_url(cls, url):
        import redis  # imported here so local runs and tests do not need a server

        return cls(redis.Redis.from_url(url, decode_responses=True))

    def create(self, url):
        for _ in range(10):
            code = new_code()
            # nx=True only sets the key if it does not exist, so codes never collide
            if self._r.set(f"link:{code}:url", url, nx=True):
                self._r.set(f"link:{code}:created_at", now())
                return code
        raise RuntimeError("could not allocate a unique short code")

    def resolve(self, code):
        url = self._r.get(f"link:{code}:url")
        if url is None:
            return None
        self._r.incr(f"link:{code}:clicks")
        return url

    def stats(self, code):
        url = self._r.get(f"link:{code}:url")
        if url is None:
            return None
        return {
            "code": code,
            "url": url,
            "clicks": int(self._r.get(f"link:{code}:clicks") or 0),
            "created_at": self._r.get(f"link:{code}:created_at"),
        }

    def ping(self):
        return bool(self._r.ping())


def create_app(store=None):
    app = Flask(__name__)

    if store is None:
        redis_url = os.environ.get("REDIS_URL")
        store = RedisStore.from_url(redis_url) if redis_url else MemoryStore()

    @app.get("/")
    def index():
        return jsonify(
            service="docker-url-shortener",
            endpoints=[
                "GET /health",
                "GET /ready",
                "POST /shorten",
                "GET /{code}",
                "GET /stats/{code}",
            ],
        )

    @app.get("/health")
    def health():
        # Liveness: the process is up. Does not touch Redis.
        return jsonify(status="ok")

    @app.get("/ready")
    def ready():
        # Readiness: the app can reach its storage.
        try:
            store.ping()
        except Exception:
            return jsonify(status="unavailable"), 503
        return jsonify(status="ready")

    @app.post("/shorten")
    def shorten():
        body = request.get_json(silent=True)
        url = body.get("url") if isinstance(body, dict) else None
        if not is_valid_url(url):
            return jsonify(error="'url' must be an absolute http or https URL"), 400

        code = store.create(url)
        base = (os.environ.get("BASE_URL") or request.host_url).rstrip("/")
        return jsonify(code=code, url=url, short_url=f"{base}/{code}"), 201

    @app.get("/stats/<code>")
    def stats(code):
        link = store.stats(code) if CODE_RE.fullmatch(code) else None
        if link is None:
            return jsonify(error="not found"), 404
        return jsonify(link)

    @app.get("/<code>")
    def follow(code):
        target = store.resolve(code) if CODE_RE.fullmatch(code) else None
        if target is None:
            return jsonify(error="not found"), 404
        return redirect(target, code=302)

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=8000)
