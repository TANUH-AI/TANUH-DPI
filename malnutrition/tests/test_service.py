"""Security and behaviour tests. Run from the repository root:   python -m pytest malnutrition/tests -q  (needs requirements-dev.txt)

They run the real model on tiny test images (no child photos) and use a fake bucket, so no cloud access is needed.
"""
import io
import json
import logging
import os
import sys
import tempfile
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fastapi.testclient import TestClient
from PIL import Image

import config
import server
import storage as storage_mod
import weights

CLIN = {c: 1.0 for c in server.v2m.CLINICAL_COLS}


def img(fmt="JPEG", size=(120, 160), noise=False):
    im = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3)) if noise else Image.new("RGB", size, (150, 120, 100))
    b = io.BytesIO()
    im.save(b, fmt)
    return b.getvalue()


class FakeStorage:
    def __init__(self):
        self.objects, self.refuse = {}, False

    def put(self, sid, name, data):
        self.objects[(sid, name)] = data

    def sign(self, sid, name, seconds=600):
        if self.refuse:
            raise storage_mod.SigningUnavailable("no")
        return f"https://storage.example/{sid}/{name}?X-Goog-Expires={seconds}&X-Goog-Signature=abc"

    def delete_session(self, sid):
        for k in [k for k in self.objects if k[0] == sid]:
            del self.objects[k]

    def list_sessions(self):
        return {}


@pytest.fixture(scope="module")
def client():
    with TestClient(server.app) as c:
        assert c.get("/api/v1/status").json()["pipeline"]["available"]
        yield c


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(config, "API_KEYS", set())
    monkeypatch.setattr(config, "SIGNED_URLS", "off")
    monkeypatch.setattr(server, "_storage", None)
    server._sessions.clear()


def analyze(client, files=None, **kw):
    files = files or {"front": ("secret_child_name.jpg", img(), "image/jpeg")}
    return client.post("/api/v1/analyze", files=files, **kw)


# ---------------------------------------------------------------- happy path and headers
def test_analyze_and_downloads_hold_no_photos_or_clinical_values(client):
    r = analyze(client, data={"clinical": json.dumps(CLIN)})
    assert r.status_code == 200
    j = r.json()
    sid = j["session_id"]
    assert len(sid) == 32 and j["prediction"]["label"] in server.v2m.CLASS_NAMES
    assert j["inputs"]["clinical_values"] == CLIN                     # the live response shows the user's own input
    d = client.get(f"/api/v1/sessions/{sid}/result.json")
    assert d.status_code == 200
    body = d.json()
    assert "images" not in body and "clinical_values" not in body["inputs"]
    assert "base64" not in d.text and "secret_child_name" not in d.text
    assert client.get(f"/api/v1/sessions/{sid}/report.docx").content[:2] == b"PK"
    draft = client.get(f"/api/v1/sessions/{sid}/draft.docx")
    assert draft.status_code == 200 and draft.content[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(draft.content)) as z:
        doc = z.read("word/document.xml").decode()
        assert not any(n.startswith("word/media/") for n in z.namelist())     # no photos
    assert "(DRAFT)" in doc and "[to be completed]" in doc
    assert client.delete(f"/api/v1/sessions/{sid}").json() == {"deleted": True}
    assert client.get(f"/api/v1/sessions/{sid}/result.json").status_code == 404


def test_security_headers_and_no_docs(client):
    r = client.get("/api/v1/health")
    h = r.headers
    assert h["cache-control"] == "no-store" and h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY" and h["referrer-policy"] == "no-referrer"
    assert "server" not in h
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_status_does_not_leak_paths_or_errors(client):
    s = client.get("/api/v1/status").json()
    assert s["pipeline"]["error"] == "" and "\\" not in json.dumps(s) and "MODELS" not in json.dumps(s)


# ---------------------------------------------------------------- uploads
def test_large_upload_never_touches_disk(client):
    before = set(os.listdir(tempfile.gettempdir()))
    big = img("PNG", (900, 900), noise=True)                          # about 2.4 MB, above Starlette's 1 MB spool size
    assert len(big) > 2_000_000
    assert analyze(client, {"front": ("a.png", big, "image/png")}).status_code == 200
    assert set(os.listdir(tempfile.gettempdir())) - before == set()


def test_rejects_non_image_wrong_format_and_empty(client):
    assert analyze(client, {"front": ("a.jpg", b"not an image", "image/jpeg")}).status_code == 422
    assert analyze(client, {"front": ("a.gif", img("GIF"), "image/gif")}).status_code == 415
    assert analyze(client, {"front": ("a.jpg", b"", "image/jpeg")}).status_code == 400
    assert client.post("/api/v1/analyze").status_code == 400


def test_rejects_pixel_bomb_by_header(client, monkeypatch):
    monkeypatch.setattr(config, "MAX_MEGAPIXELS", 1)
    r = analyze(client, {"front": ("a.png", img("PNG", (2000, 1000)), "image/png")})
    assert r.status_code == 413


def test_rejects_oversize_body_before_parsing(client, monkeypatch):
    monkeypatch.setattr(server, "MAX_BODY", 50_000)
    r = analyze(client, {"front": ("a.png", img("PNG", (400, 400), noise=True), "image/png")})
    assert r.status_code == 413 and r.json()["error"]


def test_rejects_bad_clinical_values(client):
    for bad in ["not json", json.dumps({**CLIN, "Height": "NaN"}), json.dumps({**CLIN, "Weight": 1e12}),
                json.dumps({}), json.dumps({"Shoe size": 1}), json.dumps([1, 2])]:
        assert analyze(client, data={"clinical": bad}).status_code == 400


def test_draft_report_has_no_measurement_values(client):
    r = analyze(client, data={"clinical": json.dumps({"Height": 123.456, "Weight": 17.25})})
    draft = client.get(f"/api/v1/sessions/{r.json()['session_id']}/draft.docx").content
    with zipfile.ZipFile(io.BytesIO(draft)) as z:
        doc = z.read("word/document.xml").decode()
    assert "Height, Weight" in doc and "123.456" not in doc and "17.25" not in doc


def test_partial_clinical_values_are_completed(client):
    r = analyze(client, data={"clinical": json.dumps({"Height": 110, "Weight": 17, "Age": 48})})
    assert r.status_code == 200, r.text
    inputs = r.json()["inputs"]
    vals, src = inputs["clinical_values"], inputs["clinical_sources"]
    assert vals["BMI"] == 14.05 and src["BMI"] == "calculated"
    assert [src[c] for c in ("Height", "Weight", "Age")] == ["entered"] * 3
    assert src["MUAC"] == src["stunting"] == "average"
    assert not any("restates" in f for f in r.json()["flags"])


def test_validation_errors_do_not_echo_input(client):
    r = analyze(client, data={"clinical": "SECRET-VALUE" * 400})
    assert r.status_code == 422 and "SECRET-VALUE" not in r.text


# ---------------------------------------------------------------- access control and load
def test_api_key(client, monkeypatch):
    monkeypatch.setattr(config, "API_KEYS", {"good-key"})
    assert client.get("/api/v1/health").status_code == 200                 # health stays open for the load balancer
    assert client.get("/api/v1/status").status_code == 401
    assert analyze(client).status_code == 401
    assert client.get("/api/v1/status", headers={"X-API-Key": "bad"}).status_code == 401
    assert client.get("/api/v1/status", headers={"X-API-Key": "good-key"}).status_code == 200


def test_session_ids_are_validated(client):
    for sid in ["../etc/passwd", "short", "g" * 32, "A" * 32]:
        assert client.get(f"/api/v1/sessions/{sid}/result.json").status_code == 404


def test_busy_server_answers_429(client, monkeypatch):
    monkeypatch.setattr(server, "_inflight", config.MAX_CONCURRENT + config.MAX_QUEUED)
    assert analyze(client).status_code == 429
    monkeypatch.setattr(server, "_inflight", 0)


def _asgi_post(path="/api/v1/analyze", headers=()):
    """Drive the outer ASGI app directly: returns (status, body_reads, inflight_while_reading)."""
    import asyncio
    seen = {"reads": 0, "status": None}

    async def receive():
        seen["reads"] += 1
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            seen["status"] = msg["status"]

    scope = {"type": "http", "method": "POST", "path": path, "headers": list(headers), "query_string": b"",
             "http_version": "1.1", "scheme": "http", "server": ("test", 80), "client": ("127.0.0.1", 1)}
    asyncio.run(server.app(scope, receive, send))
    return seen


def test_busy_server_is_refused_before_the_upload_is_read(client, monkeypatch):
    """The 429 comes from the outer guard: not one byte of the request body is read, let alone decoded."""
    monkeypatch.setattr(server, "_inflight", config.MAX_CONCURRENT + config.MAX_QUEUED)
    seen = _asgi_post(headers=[(b"content-type", b"multipart/form-data; boundary=x"), (b"content-length", b"1000")])
    assert seen["status"] == 429
    assert seen["reads"] == 0
    assert server._inflight == config.MAX_CONCURRENT + config.MAX_QUEUED     # a refused request holds no slot


def test_an_admitted_request_always_gives_its_slot_back(client, monkeypatch):
    monkeypatch.setattr(server, "_inflight", 0)
    for files in ({"front": ("a.jpg", img(), "image/jpeg")}, {"front": ("a.txt", b"not an image", "text/plain")}, {}):
        client.post("/api/v1/analyze", files=files or None)      # ok, 422 (not an image) and 400 (no file)
        assert server._inflight == 0
    assert analyze(client).status_code == 200 and server._inflight == 0


def test_requests_without_a_valid_key_do_not_use_a_slot(client, monkeypatch):
    monkeypatch.setattr(config, "API_KEYS", {"k" * 20})
    monkeypatch.setattr(server, "_inflight", config.MAX_CONCURRENT + config.MAX_QUEUED)
    assert _asgi_post()["status"] == 401                         # not 429: unauthenticated callers learn nothing about load


def test_thumbnails_and_clinical_values_are_not_kept_in_memory(client):
    r = analyze(client, data={"clinical": json.dumps(CLIN)})
    assert r.status_code == 200
    body = r.json()
    assert "images" in body and body["inputs"]["clinical_values"]            # the first response still has them
    kept = server._sessions[body["session_id"]]["result"]
    assert "images" not in kept
    assert "clinical_values" not in kept["inputs"]
    assert client.get(f"/api/v1/sessions/{body['session_id']}/result.json").status_code == 200   # downloads still work
    assert client.get(f"/api/v1/sessions/{body['session_id']}/report.docx").status_code == 200


def test_path_prefix_is_stripped(client, monkeypatch):
    monkeypatch.setattr(config, "ROOT_PATH", "/malnutrition")
    assert client.get("/malnutrition/api/v1/health").status_code == 200
    assert client.get("/api/v1/health").status_code == 200


# ---------------------------------------------------------------- bucket and signed URLs
def test_signed_urls_only(client, monkeypatch):
    fake = FakeStorage()
    monkeypatch.setattr(server, "_storage", fake)
    monkeypatch.setattr(config, "SIGNED_URLS", "only")
    sid = analyze(client).json()["session_id"]
    assert {n for s, n in fake.objects if s == sid} == {"result.json", "report.docx"}
    assert b"base64" not in fake.objects[(sid, "result.json")] and b"clinical_values" not in fake.objects[(sid, "result.json")]
    assert client.get(f"/api/v1/sessions/{sid}/result.json").status_code == 404      # the API never streams in 'only'
    assert client.get(f"/api/v1/sessions/{sid}/report.docx").status_code == 404
    links = client.get(f"/api/v1/sessions/{sid}/links").json()
    assert links["result_json"].startswith("https://storage.example/") and links["expires_in"] == config.SIGNED_URL_SECONDS
    fake.refuse = True
    assert client.get(f"/api/v1/sessions/{sid}/links").status_code == 503
    client.delete(f"/api/v1/sessions/{sid}")
    assert not fake.objects                                                           # bucket copies are deleted too


def test_links_are_off_by_default(client, monkeypatch):
    monkeypatch.setattr(server, "_storage", FakeStorage())
    sid = analyze(client).json()["session_id"]
    assert client.get(f"/api/v1/sessions/{sid}/links").status_code == 404


def test_expired_sessions_are_removed_from_memory_and_bucket(client, monkeypatch):
    fake = FakeStorage()
    monkeypatch.setattr(server, "_storage", fake)
    sid = analyze(client).json()["session_id"]
    server._sessions[sid]["t"] -= config.SESSION_TTL_S + 5
    server._expire()
    assert sid not in server._sessions and not fake.objects


def test_config_rejects_signed_urls_without_bucket(monkeypatch):
    import importlib
    monkeypatch.setenv("MAL_SIGNED_URLS", "only")
    monkeypatch.setenv("MAL_STORAGE_BACKEND", "local")
    with pytest.raises(SystemExit):
        importlib.reload(config)
    monkeypatch.delenv("MAL_SIGNED_URLS")
    monkeypatch.delenv("MAL_STORAGE_BACKEND")
    importlib.reload(config)


# ---------------------------------------------------------------- logs and weights
def test_logs_carry_no_file_names_or_session_ids(client, caplog):
    with caplog.at_level(logging.DEBUG):
        sid = analyze(client, {"front": ("secret_child_name.jpg", img(), "image/jpeg")}).json()["session_id"]
        client.get(f"/api/v1/sessions/{sid}/result.json")
        analyze(client, {"front": ("secret_child_name.jpg", b"junk", "image/jpeg")})
    text = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore")))
    assert "analysis done" in text                                  # the service logs events, just never the data
    assert "secret_child_name" not in text and sid not in text


def test_weights_with_wrong_hash_or_missing_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(weights, "MODELS", tmp_path)
    monkeypatch.delenv("MAL_MODELS_URI", raising=False)
    with pytest.raises(weights.WeightsError, match="missing"):
        weights.ensure()
    (tmp_path / server.v2m.WEIGHTS_NAME).write_bytes(b"tampered")
    with pytest.raises(weights.WeightsError, match="wrong hash"):
        weights.ensure()


def test_download_with_wrong_hash_is_discarded(tmp_path, monkeypatch):
    monkeypatch.setattr(weights, "MODELS", tmp_path)
    monkeypatch.setenv("MAL_MODELS_URI", "gs://bucket/MODELS")
    monkeypatch.setattr(weights, "_download", lambda uri, name, target: target.write_bytes(b"evil"))
    with pytest.raises(weights.WeightsError, match="wrong hash"):
        weights.ensure()
    assert not any(tmp_path.iterdir())                                                # nothing left behind, nothing loaded
