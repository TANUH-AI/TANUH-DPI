"""Signed download links of the desktop apps: python -m unittest common.tests.test_downloads (no network, no credentials)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from common import downloads as d

APP = "KaryoAI-windows-x86_64.zip"
OTHER = "pf-redact-macos.zip"


class FakeBucket:
    def __init__(self, names, sign_error=None, list_error=None):
        self.names, self.sign_error, self.list_error, self.calls, self.listed = names, sign_error, list_error, [], 0

    def list_blobs(self, prefix, timeout):
        self.listed += 1
        if self.list_error:
            raise self.list_error
        return [SimpleNamespace(name=prefix + n, size=2 * 1024 * 1024) for n in self.names]

    def blob(self, name):
        def sign(**kw):
            self.calls.append((name, kw))
            if self.sign_error:
                raise self.sign_error
            return "https://storage.googleapis.com/bucket/" + name + "?X-Goog-Signature=x"
        return SimpleNamespace(generate_signed_url=sign)


class Downloads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(d, "LOCAL_DIR", self.dir), mock.patch.object(d, "_signing_args", lambda: {}),
                  mock.patch.multiple(d, APPS_BUCKET="bucket", _sizes={}, _sizes_until=0.0, _no_signing_until=0.0)):
            p.start()
            self.addCleanup(p.stop)

    def use(self, bucket):
        p = mock.patch.object(d, "_bucket", lambda: bucket)
        p.start()
        self.addCleanup(p.stop)
        return bucket

    def names(self):
        return [x["filename"] for x in d.list_available_downloads()]

    def test_app_in_bucket_is_signed_and_listed(self):
        b = self.use(FakeBucket([APP, OTHER, "secret.zip"]))
        self.assertTrue(d.get_signed_url(APP).startswith("https://storage.googleapis.com/bucket/downloads/" + APP))
        self.assertEqual(b.calls[0][1]["expiration"].total_seconds(), 600)
        self.assertEqual(b.calls[0][1]["method"], "GET")
        self.assertEqual(d.list_available_downloads(), [{"filename": APP, "size_mb": 2.0, "url": "/downloads/" + APP}])
        self.assertEqual(b.listed, 1)                       # the listing is remembered

    def test_only_known_apps_are_signed(self):
        b = self.use(FakeBucket([OTHER, "secret.zip"]))
        for name in (OTHER, "secret.zip", "../" + APP, "KaryoAI-linux-x86_64.zip"):
            self.assertIsNone(d.get_signed_url(name))
        self.assertEqual(b.calls, [])

    def test_no_signing_right_falls_back_to_the_local_copy(self):
        b = self.use(FakeBucket([APP], sign_error=PermissionError()))
        self.assertEqual(self.names(), [])                  # never offered when it cannot be delivered
        (self.dir / APP).write_bytes(b"x")
        self.assertEqual(self.names(), [APP])
        self.assertIsNone(d.get_signed_url(APP))
        self.assertEqual(d.get_local_path(APP), self.dir / APP)
        self.assertEqual(len(b.calls), 1)                   # no new attempt on every click

    def test_unreadable_bucket_leaves_the_other_downloads_alone(self):
        self.use(FakeBucket([], list_error=OSError()))
        (self.dir / OTHER).write_bytes(b"x")
        self.assertEqual(self.names(), [OTHER])

    def test_switched_off(self):
        b = self.use(FakeBucket([APP]))
        with mock.patch.object(d, "APPS_BUCKET", ""):
            self.assertIsNone(d.get_signed_url(APP))
        self.assertEqual(b.listed, 0)


if __name__ == "__main__":
    unittest.main()
