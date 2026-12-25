"""Service tests. No Redis, bucket or model files are needed: Redis is faked, files go to a temporary folder and the
pipeline runs in its classical (network free) mode on a drawn test metaphase. No real cell images.

    python -m unittest karyotype.tests.test_service -v          (from the repository root)
"""
import fnmatch
import io
import os
import random
import tempfile
import threading
import time
import unittest
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFile

TMP = tempfile.mkdtemp(prefix="karyo-test-")
os.environ.update(KARYO_ROOT=os.path.join(TMP, "no-models"), STORAGE_BACKEND="local",
                  KARYOTYPE_DATA_DIR=os.path.join(TMP, "jobs"), KARYOTYPE_AUTH_ENABLED="false",
                  KARYOTYPE_SECRET_KEY="unit-test-key", REDIS_URL="redis://127.0.0.1:1/0",
                  SESSION_LOGGER_URL="http://127.0.0.1:1")

from fastapi.testclient import TestClient  # noqa: E402
from jose import jwt  # noqa: E402

from common.rate_limit import RateLimitMiddleware  # noqa: E402
from karyotype import tasks, weights  # noqa: E402
from karyotype.app import config, jobs, main, state, storage  # noqa: E402
from karyotype.PIPELINE import run as pipeline  # noqa: E402


class FakeRedis:
    def __init__(self):
        self.data, self.locks = {}, {}

    def get(self, k):
        value, until = self.data.get(k, (None, None))
        if until is not None and until < time.time():
            self.data.pop(k)
            return None
        return value

    def set(self, k, v, ex=None):
        self.data[k] = (v, time.time() + ex if ex else None)

    def delete(self, *keys):
        for k in keys:
            self.data.pop(k, None)

    def exists(self, k):
        return int(self.get(k) is not None)

    def ping(self):
        return True

    def scan_iter(self, match):
        return [k for k in list(self.data) if fnmatch.fnmatch(k, match)]

    def lock(self, name, **_kw):
        return self.locks.setdefault(name, threading.Lock())


def metaphase_png(n=14, seed=3):
    """Drawn banded rods on a light background."""
    rnd = random.Random(seed)
    canvas = Image.new("L", (900, 900), 232)
    for i in range(n):
        length, width = rnd.randint(60, 140), rnd.randint(20, 28)
        rod = Image.new("L", (width, length), 0)
        ImageDraw.Draw(rod).rounded_rectangle([0, 0, width - 1, length - 1], radius=width // 2, fill=255)
        body = Image.new("L", (width, length), 95)
        d = ImageDraw.Draw(body)
        for y in range(6, length - 6, 14):
            d.rectangle([0, y, width, y + rnd.randint(3, 8)], fill=rnd.randint(35, 70))
        angle = rnd.uniform(-60, 60)
        body, rod = body.rotate(angle, expand=True), rod.rotate(angle, expand=True)
        cx, cy = 110 + (i % 4) * 220, 110 + (i // 4) * 220
        canvas.paste(body, (cx - body.width // 2, cy - body.height // 2), rod)
    out = io.BytesIO()
    canvas.save(out, "PNG")
    return out.getvalue()


def without_times(o):
    if isinstance(o, dict):
        return {k: without_times(v) for k, v in o.items() if k not in ("at", "generated")}
    if isinstance(o, list):
        return [without_times(v) for v in o]
    return o


REAL_ANALYZE = pipeline.analyze
PNG = metaphase_png()


def analyze_as_trained(raw, filename="upload"):
    """The drawn image goes through the classical fallback; mark it trained so the service accepts it."""
    s = REAL_ANALYZE(raw, filename)
    for stage in ("detection", "classification"):
        s.stages[stage]["mode"] = "trained"
    s._recompute()
    return s


class Base(unittest.TestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.store = storage.LocalStorage(Path(TMP) / uuid.uuid4().hex)
        self.logged = []

        def run_now(args=None, **_kw):
            tasks.run_job(args[0])

        for p in (mock.patch.object(jobs, "_CLIENT", self.redis),
                  mock.patch.object(storage, "_STORE", self.store),
                  mock.patch.object(weights, "present", lambda: True),
                  mock.patch.object(weights, "ensure", lambda: None),
                  mock.patch.object(pipeline, "analyze", analyze_as_trained),
                  mock.patch.object(tasks.process_karyotype_job, "apply_async", run_now),
                  mock.patch.object(tasks.httpx, "post", lambda url, **kw: self.logged.append(kw.get("json"))),
                  mock.patch.object(RateLimitMiddleware, "_get_redis", side_effect=ConnectionError("no redis"))):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(main.app)

    def submit(self, data=PNG, name="patient_name_103064.png", headers=None):
        return self.client.post("/api/v1/jobs", files={"file": (name, data, "image/png")}, headers=headers or {})

    def done(self):
        r = self.submit()
        self.assertEqual(r.status_code, 202, r.text)
        job_id = r.json()["job_id"]
        status = self.client.get(f"/api/v1/jobs/{job_id}").json()
        self.assertEqual(status["status"], "complete", status)
        return job_id


class SessionState(unittest.TestCase):
    def test_round_trip_and_corrections(self):
        original = analyze_as_trained(PNG, "t.png")
        restored = state.load(state.dump(original))
        self.assertEqual(restored.result, original.result)
        ids = [c["id"] for c in original.result["chromosomes"]]
        self.assertGreaterEqual(len(ids), 8)
        ops = [{"op": "relabel", "id": ids[0], "value": "5"}, {"op": "relabel", "id": ids[1], "value": "5"},
               {"op": "pair", "ids": [ids[0], ids[1]]}, {"op": "verify", "id": ids[0]},
               {"op": "delete", "id": ids[2]}, {"op": "unpair", "id": ids[3]}]
        a = original.apply(ops)
        b = restored.apply(ops)
        self.assertEqual(without_times(b), without_times(a))
        again = state.load(state.dump(restored))            # corrections survive a second save
        self.assertEqual(without_times(again.result), without_times(a))
        self.assertEqual(without_times(again.apply([{"op": "restore", "id": ids[2]}])),
                         without_times(original.apply([{"op": "restore", "id": ids[2]}])))
        self.assertTrue(again.pdf().startswith(b"%PDF"))

    def test_pickled_arrays_are_refused(self):
        buf = io.BytesIO()
        np.savez(buf, meta=np.array([{"a": 1}], dtype=object))
        with self.assertRaises(ValueError):
            state.load(buf.getvalue())


class Api(Base):
    def test_health_status_docs(self):
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        s = self.client.get("/api/v1/status").json()
        self.assertEqual(s["limits"]["max_upload_mb"], 25)
        self.assertIn("classification", s["stages"])
        self.assertEqual(self.client.get("/api/v1/docs").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/openapi.json").json()["servers"], [{"url": "../.."}])
        self.assertEqual(self.client.post("/api/v1/token", json={}).status_code, 403)

    def test_full_flow(self):
        job_id = self.done()
        self.assertIsNone(self.store.get(job_id, "input"), "the upload must be deleted after analysis")
        self.assertEqual(self.logged, [{"service": "karyotype", "ip_address": "unknown"}])
        full = self.client.get(f"/api/v1/jobs/{job_id}/results").json()
        self.assertEqual(full["schema_version"], "karyo-result/1.0")
        self.assertEqual(full["session_id"], job_id)
        self.assertNotIn("images", full)
        with_img = self.client.get(f"/api/v1/jobs/{job_id}/results", params={"include_images": True}).json()
        self.assertTrue(with_img["images"]["karyogram"].startswith("data:image/"))
        summary = self.client.get(f"/api/v1/jobs/{job_id}/results", params={"view": "summary"}).json()
        self.assertEqual(summary["view"], "summary")
        self.assertTrue(summary["requires_expert_review"])
        self.assertEqual(summary["links"]["report_pdf"], f"/karyotype/api/v1/jobs/{job_id}/files/report.pdf")

        cid = full["chromosomes"][0]["id"]
        r = self.client.post(f"/api/v1/jobs/{job_id}/corrections", params={"include_images": True},
                             json={"corrections": [{"op": "relabel", "id": cid, "value": "X"},
                                                   {"op": "verify", "id": cid}]})
        self.assertEqual(r.status_code, 200, r.text)
        fixed = next(c for c in r.json()["chromosomes"] if c["id"] == cid)
        self.assertEqual(fixed["classification"]["label"], "X")
        self.assertTrue(fixed["provenance"]["human_verified"])
        after = self.client.get(f"/api/v1/jobs/{job_id}/results").json()
        self.assertEqual(next(c for c in after["chromosomes"] if c["id"] == cid)["classification"]["label"], "X")

        for name, magic in (("result.json", b"{"), ("report.docx", b"PK"), ("draft.docx", b"PK"),
                            ("report.pdf", b"%PDF"), ("karyogram.png", b"\x89PNG")):
            f = self.client.get(f"/api/v1/jobs/{job_id}/files/{name}")
            self.assertEqual(f.status_code, 200, f"{name}: {f.text[:200]}")
            self.assertTrue(f.content.startswith(magic), name)
            self.assertIn("patient_name_103064", f.headers["content-disposition"])
        self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}/files/state.npz").status_code, 404)
        draft = self.client.get(f"/api/v1/jobs/{job_id}/files/draft.docx").content
        with zipfile.ZipFile(io.BytesIO(draft)) as z:
            body, parts = z.read("word/document.xml").decode(), z.namelist()
        self.assertIn("Cytogenetics report (DRAFT)", body)
        self.assertIn("[to be completed]", body)
        self.assertIn("word/media/image1.png", parts)

        self.assertEqual(self.client.delete(f"/api/v1/jobs/{job_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}").status_code, 404)
        self.assertEqual(self.store.list_jobs(), {})

    def test_bad_requests(self):
        self.assertEqual(self.submit(b"").status_code, 400)
        with mock.patch.object(config, "MAX_UPLOAD_BYTES", 10):
            self.assertEqual(self.submit().status_code, 413)
        with mock.patch.object(weights, "present", lambda: False):
            self.assertEqual(self.submit().status_code, 503)
            self.assertEqual(self.client.get("/api/v1/health").status_code, 503)
        self.assertEqual(self.client.get("/api/v1/jobs/..%2F..%2Fetc").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/jobs/" + "0" * 32).status_code, 404)
        job_id = self.done()
        url = f"/api/v1/jobs/{job_id}/corrections"
        self.assertEqual(self.client.post(url, json={"corrections": []}).status_code, 400)
        self.assertEqual(self.client.post(url, json={"corrections": [{"op": "explode", "id": 1}]}).status_code, 422)
        r = self.client.post(url, json={"corrections": [{"op": "relabel", "id": 9999, "value": "1"}]})
        self.assertEqual(r.status_code, 400, r.text)

    def test_queue_cap(self):
        """New jobs get 429 while KARYOTYPE_MAX_QUEUED jobs are queued or processing; nothing of them is stored."""
        self.assertEqual(config.MAX_QUEUED, 20)                                 # default
        waiting = [uuid.uuid4().hex for _ in range(2)]
        jobs.write(waiting[0], status="queued", owner="anonymous")
        jobs.write(waiting[1], status="processing", owner="anonymous")
        jobs.write(uuid.uuid4().hex, status="complete", owner="anonymous")    # finished jobs do not count
        jobs.write(uuid.uuid4().hex, status="error", owner="anonymous")
        self.assertEqual(self.client.get("/api/v1/stats").json(), {"active_jobs": 2})
        with mock.patch.object(config, "MAX_QUEUED", 2):
            r = self.submit()
            self.assertEqual(r.status_code, 429, r.text)
            self.assertIn("queue is full", r.json()["detail"])
            self.assertEqual(self.store.list_jobs(), {}, "a refused upload is not stored")
            jobs.write(waiting[1], status="complete")                       # one slot frees up
            self.assertEqual(self.submit().status_code, 202)
        self.assertEqual(self.client.get("/api/v1/status").json()["limits"]["max_queued_jobs"], 20)

    def test_pixel_limit(self):
        """Images over KARYOTYPE_MAX_MEGAPIXELS get 413 from the header alone, before any pixel is decoded."""
        self.assertEqual(config.MAX_MEGAPIXELS, 50)                             # default
        self.assertEqual(self.client.get("/api/v1/status").json()["limits"]["max_megapixels"], 50)
        big = io.BytesIO()
        Image.new("1", (8000, 6500)).save(big, "PNG")                         # 52 MP, a few kB on disk
        decoded = []
        real_load = ImageFile.ImageFile.load
        with mock.patch.object(ImageFile.ImageFile, "load", lambda im, *a, **k: decoded.append(im.size) or real_load(im, *a, **k)):
            r = self.submit(big.getvalue(), "big.png")
        self.assertEqual(r.status_code, 413, r.text)
        self.assertIn("50 megapixels", r.json()["detail"])
        self.assertNotIn((8000, 6500), decoded, "the pixels must not be decoded to find the size")
        self.assertEqual(self.store.list_jobs(), {})
        with mock.patch.object(config, "MAX_PIXELS", 900 * 900 - 1):           # the 900 x 900 test image, just over
            self.assertEqual(self.submit().status_code, 413)
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000):                # Pillow's own bomb guard also gives 413
            self.assertEqual(self.submit().status_code, 413)
        self.assertEqual(self.store.list_jobs(), {})
        self.assertEqual(self.submit().status_code, 202)                       # 0.81 MP passes

    def test_signed_links_are_off_by_default(self):
        self.assertEqual(config.SIGNED_URLS, "off")
        self.assertFalse(self.client.get("/api/v1/status").json()["signed_links"])
        job_id = self.done()
        self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}/links/report.pdf").status_code, 404)
        for name in main.FILES:
            self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}/files/{name}").status_code, 200, name)
        self.assertIsNone(self.store.get(job_id, "report.pdf"), "nothing is copied to the bucket for a link")

    def test_unreadable_image_becomes_a_job_error(self):
        r = self.submit(b"this is not an image", "x.png")
        job_id = r.json()["job_id"]
        status = self.client.get(f"/api/v1/jobs/{job_id}").json()
        self.assertEqual(status["status"], "error")
        self.assertIn(status["http_status"], (400, 415, 422))
        self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}/results").status_code, status["http_status"])
        self.assertIsNone(self.store.get(job_id, "input"))

    def test_untrained_fallback_is_never_published(self):
        with mock.patch.object(pipeline, "analyze", REAL_ANALYZE):
            job_id = self.submit().json()["job_id"]
        status = self.client.get(f"/api/v1/jobs/{job_id}").json()
        self.assertEqual((status["status"], status["http_status"]), ("error", 500))
        self.assertIsNone(self.store.get(job_id, "result.json.gz"))

    def test_queue_down(self):
        with mock.patch.object(tasks.process_karyotype_job, "apply_async", side_effect=ConnectionError("down")):
            self.assertEqual(self.submit().status_code, 503)
        self.assertEqual(self.store.list_jobs(), {})

    def test_sweep_removes_files_of_expired_jobs(self):
        job_id = self.done()
        with mock.patch.object(config, "SWEEP_GRACE_SECONDS", -1):
            self.assertEqual(main.sweep(), 0)               # record still alive
            self.redis.delete(jobs.key(job_id))
            self.assertEqual(main.sweep(), 1)
        self.assertEqual(self.store.list_jobs(), {})


class Auth(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"KARYOTYPE_AUTH_ENABLED": "true"})
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def bearer(sub, key="unit-test-key", minutes=5):
        exp = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        return {"Authorization": "Bearer " + jwt.encode({"sub": sub, "type": "demo", "exp": exp}, key, "HS256")}

    def test_tokens(self):
        self.assertEqual(self.submit().status_code, 401)
        self.assertEqual(self.submit(headers=self.bearer("a@example.org", key="other")).status_code, 401)
        self.assertEqual(self.submit(headers=self.bearer("a@example.org", minutes=-5)).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/status").status_code, 200)       # public

    def test_jobs_are_private_to_their_owner(self):
        mine, other = self.bearer("a@example.org"), self.bearer("b@example.org")
        job_id = self.submit(headers=mine).json()["job_id"]
        for path in (f"/api/v1/jobs/{job_id}", f"/api/v1/jobs/{job_id}/results", f"/api/v1/jobs/{job_id}/files/report.pdf"):
            self.assertEqual(self.client.get(path, headers=mine).status_code, 200, path)
            self.assertEqual(self.client.get(path, headers=other).status_code, 404, path)
            self.assertEqual(self.client.get(path).status_code, 401, path)
        self.assertEqual(self.client.delete(f"/api/v1/jobs/{job_id}", headers=other).status_code, 404)


class Platform(Base):
    """Paths behind the load balancer, signed download links, metrics."""

    def test_public_prefix_is_accepted(self):
        self.assertEqual(self.client.get("/karyotype/api/v1/health").status_code, 200)
        job_id = self.done()
        self.assertEqual(self.client.get(f"/karyotype/api/v1/jobs/{job_id}").json()["status"], "complete")
        self.assertEqual(self.client.get("/karyotype/api/v1/docs").status_code, 200)
        self.assertEqual(self.client.get("/karyotypeX/api/v1/health").status_code, 404)

    def test_metrics_only_without_the_load_balancer(self):
        self.assertEqual(self.client.get("/metrics").status_code, 200)
        self.assertEqual(self.client.get("/metrics", headers={"X-Forwarded-For": "1.2.3.4"}).status_code, 404)

    def test_signed_links(self):
        p = mock.patch.object(config, "SIGNED_URLS", "auto")              # off by default; switched on here
        p.start()
        self.addCleanup(p.stop)
        job_id = self.done()
        url = f"/api/v1/jobs/{job_id}/links/report.pdf"
        self.assertEqual(self.client.get(url).status_code, 503)              # local storage cannot sign
        self.assertIsNone(self.store.get(job_id, "report.pdf"), "nothing left behind when signing fails")
        signed = []

        def sign(job, name, *, filename, mime, seconds):
            signed.append((job, name, filename, mime, seconds))
            return f"https://storage.googleapis.com/b/{name}?X-Goog-Signature=abc"

        with mock.patch.object(self.store, "sign", sign, create=True):
            body = self.client.get(url).json()
            self.assertTrue(body["url"].startswith("https://storage.googleapis.com/b/report.pdf"))
            self.assertEqual(body["expires_in"], config.SIGNED_URL_SECONDS)
            self.assertEqual(body["filename"], f"karyotype_{job_id[:8]}_karyotype_report.pdf")
            self.assertNotIn("patient", body["filename"], "uploaded file names never go into a URL")
            self.assertTrue(self.store.get(job_id, "report.pdf").startswith(b"%PDF"))
            self.assertEqual(signed[0][3], "application/pdf")
            self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}/links/state.npz").status_code, 404)
            self.assertEqual(self.client.get(f"/api/v1/jobs/{job_id}/files/report.pdf").status_code, 200)  # auto
            with mock.patch.object(config, "SIGNED_URLS", "only"):
                r = self.client.get(f"/api/v1/jobs/{job_id}/files/result.json", follow_redirects=False)
                self.assertEqual(r.status_code, 307)
                self.assertTrue(r.headers["location"].startswith("https://storage.googleapis.com/b/result.json"))
            with mock.patch.object(config, "SIGNED_URLS", "only"), \
                    mock.patch.object(self.store, "sign", lambda *a, **k: "https://elsewhere.example/x", create=True):
                r = self.client.get(f"/api/v1/jobs/{job_id}/files/result.json", follow_redirects=False)
                self.assertEqual(r.status_code, 503, "never redirect to anything but the private bucket")
            with mock.patch.object(config, "SIGNED_URLS", "off"):
                self.assertEqual(self.client.get(url).status_code, 404)
        self.client.delete(f"/api/v1/jobs/{job_id}")
        self.assertIsNone(self.store.get(job_id, "report.pdf"), "download copies go with the job")


class LocalStorageGuards(unittest.TestCase):
    def test_paths_stay_inside_the_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, job_id = storage.LocalStorage(Path(tmp)), uuid.uuid4().hex
            s.put(job_id, "input", b"1")
            self.assertEqual(s.get(job_id, "input"), b"1")
            self.assertEqual(list(Path(tmp, job_id).iterdir()), [Path(tmp, job_id, "input")], "no temp file left")
            for bad in ("../x", "A" * 32, "", job_id + "\n", "../" + job_id):    # "$" would have accepted the newline
                with self.assertRaises(ValueError):
                    s.put(bad, "input", b"")
                with self.assertRaises(ValueError):
                    s.get(bad, "input")
                with self.assertRaises(ValueError):
                    s.delete_job(bad)
            for bad in ("../input", "other", ""):
                with self.assertRaises(ValueError):
                    s.get(job_id, bad)
            s.delete(job_id, "input")
            s.delete_job(job_id)
            self.assertFalse(Path(tmp, job_id).exists())


class WordReport(unittest.TestCase):
    def test_xml_forbidden_characters_are_dropped(self):
        from karyotype.PIPELINE.report import docx
        self.assertEqual(docx._t("a\x00b\x0bc\ud800d\ufffee\uffff\tf\n&<"), "abcde\tf\n&amp;&lt;")


class FakeBlob:
    def __init__(self, data, name):
        self.data, self.name = data, name

    def generate_signed_url(self, **kw):
        self.data.setdefault("_signed", []).append((self.name, kw))
        return f"https://storage.googleapis.com/b/{self.name}?X-Goog-Signature=x"

    @property
    def updated(self):
        return datetime.now(timezone.utc) - timedelta(seconds=120)

    def upload_from_string(self, data, content_type=None):
        self.data[self.name] = data

    def download_as_bytes(self):
        from google.api_core.exceptions import NotFound
        if self.name not in self.data:
            raise NotFound(self.name)
        return self.data[self.name]

    def delete(self):
        from google.api_core.exceptions import NotFound
        if self.data.pop(self.name, None) is None:
            raise NotFound(self.name)


class FakeBucketClient:
    def __init__(self):
        self.data = {}

    def bucket(self, _name):
        return self

    def blob(self, name):
        return FakeBlob(self.data, name)

    def list_blobs(self, prefix):
        return [FakeBlob(self.data, n) for n in list(self.data) if n.startswith(prefix)]


class CloudStorage(unittest.TestCase):
    def test_objects(self):
        client, job_id = FakeBucketClient(), uuid.uuid4().hex
        s = storage.GCSStorage("b", "karyotype", client=client)
        self.assertIsNone(s.get(job_id, "input"))
        s.put(job_id, "input", b"1")
        s.put(job_id, "state.npz", b"2")
        self.assertEqual(s.get(job_id, "state.npz"), b"2")
        self.assertIn(f"karyotype/{job_id}/input", client.data)
        self.assertAlmostEqual(s.list_jobs()[job_id], 120, delta=5)
        s.delete_job(job_id)
        self.assertEqual(client.data, {})
        for bad in ("../x", "A" * 32, ""):
            with self.assertRaises(ValueError):
                s.put(bad, "input", b"")
        with self.assertRaises(ValueError):
            s.put(job_id, "other", b"")

    def test_signing_with_the_vm_account(self):
        client, job_id = FakeBucketClient(), uuid.uuid4().hex
        s = storage.GCSStorage("b", "JOBS", client=client)

        class VmCreds:                                  # like google.auth.compute_engine.Credentials
            valid, token, service_account_email = True, "test-access-token", "sa-test@p.iam.gserviceaccount.com"

        s._creds = VmCreds()
        url = s.sign(job_id, "report.pdf", filename="karyotype_x_report.pdf", mime="application/pdf", seconds=600)
        self.assertIn("X-Goog-Signature", url)
        name, kw = client.data["_signed"][0]
        self.assertEqual(name, f"JOBS/{job_id}/report.pdf")
        self.assertEqual((kw["version"], kw["method"], kw["expiration"]), ("v4", "GET", timedelta(seconds=600)))
        self.assertEqual(kw["service_account_email"], VmCreds.service_account_email)
        self.assertEqual(kw["response_disposition"], 'attachment; filename="karyotype_x_report.pdf"')

        class UserCreds:                                # no account to sign with
            valid, token, service_account_email = True, "t", None

        s2 = storage.GCSStorage("b", "JOBS", client=client)
        s2._creds = UserCreds()
        with self.assertRaises(storage.SigningUnavailable):
            s2.sign(job_id, "report.pdf", filename="f", mime="application/pdf")
        with self.assertRaises(storage.SigningUnavailable):    # refusal remembered for a minute
            s2.sign(job_id, "report.pdf", filename="f", mime="application/pdf")


class Weights(unittest.TestCase):
    def test_manifest_check(self):
        self.assertEqual(len(weights.manifest()), 6)
        root = Path(tempfile.mkdtemp(dir=TMP))
        (root / "m.pt").write_bytes(b"model")
        good = "9372c470eeadd5ecd9c3c74c2b3cb633f8e2f2fad799250a0f70d652b6b825e4"
        with mock.patch.object(weights, "MODELS", root), mock.patch.dict(os.environ, {"KARYOTYPE_MODELS_URI": ""}):
            with mock.patch.object(weights, "manifest", lambda: {"m.pt": good}):
                self.assertTrue(weights.present())
                weights.ensure()
            with mock.patch.object(weights, "manifest", lambda: {"m.pt": "0" * 64}):
                with self.assertRaises(weights.WeightsError):
                    weights.ensure()
            with mock.patch.object(weights, "manifest", lambda: {"absent.pt": good}):
                self.assertFalse(weights.present())
                with self.assertRaises(weights.WeightsError):
                    weights.ensure()

    def test_download_is_verified_before_it_replaces_a_file(self):
        root = Path(tempfile.mkdtemp(dir=TMP))
        (root / "m.pt").write_bytes(b"previous version")
        good = "9372c470eeadd5ecd9c3c74c2b3cb633f8e2f2fad799250a0f70d652b6b825e4"
        served = [b"corrupt", b"model"]

        def download(_uri, _name, target):
            target.write_bytes(served.pop(0))

        with mock.patch.object(weights, "MODELS", root), mock.patch.object(weights, "_download", download),                 mock.patch.object(weights, "manifest", lambda: {"m.pt": good}),                 mock.patch.dict(os.environ, {"KARYOTYPE_MODELS_URI": "gs://bucket/models"}):
            with self.assertRaises(weights.WeightsError):
                weights.ensure()
            self.assertEqual((root / "m.pt").read_bytes(), b"previous version")
            weights.ensure()
            self.assertEqual((root / "m.pt").read_bytes(), b"model")
        self.assertEqual([p.name for p in root.iterdir()], ["m.pt"], "no temporary files left behind")


if __name__ == "__main__":
    unittest.main()
