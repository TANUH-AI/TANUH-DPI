"""Downloads of the desktop apps: python -m unittest common.tests.test_downloads (no network, no credentials)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from common import downloads as d

APP = "KaryoAI-windows-x86_64.zip"
OTHER = "pf-redact-macos.zip"


class FakeBucket:
    def __init__(self, names, fetch_error=None, list_error=None):
        self.names, self.fetch_error, self.list_error = names, fetch_error, list_error
        self.generation, self.listed, self.fetched = 1, 0, []

    def list_blobs(self, prefix, timeout):
        self.listed += 1
        if self.list_error:
            raise self.list_error
        return [self.blob(prefix + n) for n in self.names]

    def blob(self, name):
        generation = self.generation

        def fetch(target):
            self.fetched.append(name)
            Path(target).write_bytes(b"version %d" % generation)
            if self.fetch_error:
                raise self.fetch_error
        return SimpleNamespace(name=name, size=2 * 1024 * 1024, generation=generation, download_to_filename=fetch)


class Downloads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.cache = Path(tmp.name) / "local", Path(tmp.name) / "cache"
        self.dir.mkdir()
        p = mock.patch.multiple(d, LOCAL_DIR=self.dir, CACHE_DIR=self.cache, APPS_BUCKET="bucket", _apps={}, _apps_until=0.0)
        p.start()
        self.addCleanup(p.stop)

    def use(self, bucket):
        p = mock.patch.object(d, "_bucket", lambda: bucket)
        p.start()
        self.addCleanup(p.stop)
        return bucket

    def names(self):
        return [x["filename"] for x in d.list_available_downloads()]

    def test_app_is_listed_and_fetched_once(self):
        b = self.use(FakeBucket([APP, OTHER, "secret.zip"]))
        self.assertEqual(d.list_available_downloads(), [{"filename": APP, "size_mb": 2.0, "url": "/downloads/" + APP}])
        self.assertEqual(b.fetched, [])                     # listing fetches nothing
        for _ in range(2):
            self.assertEqual(d.get_local_path(APP).read_bytes(), b"version 1")
        self.assertEqual((b.fetched, b.listed), (["downloads/" + APP], 1))

    def test_new_version_replaces_the_old_copy(self):
        b = self.use(FakeBucket([APP]))
        d.get_local_path(APP)
        b.generation = 2
        d._apps_until = 0.0
        self.assertEqual(d.get_local_path(APP).read_bytes(), b"version 2")
        self.assertEqual(len(list(self.cache.iterdir())), 1)

    def test_only_known_apps_are_fetched(self):
        b = self.use(FakeBucket([OTHER, "secret.zip"]))
        for name in (OTHER, "secret.zip", "../" + APP, "KaryoAI-linux-x86_64.zip"):
            self.assertIsNone(d.get_local_path(name))
        self.assertEqual(b.fetched, [])

    def test_broken_fetch_is_never_served(self):
        self.use(FakeBucket([APP], fetch_error=OSError()))
        self.assertIsNone(d.get_local_path(APP))
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_local_copy_comes_first(self):
        b = self.use(FakeBucket([APP]))
        (self.dir / APP).write_bytes(b"x")
        self.assertEqual(d.get_local_path(APP), self.dir / APP)
        self.assertEqual(b.fetched, [])

    def test_unreadable_bucket_leaves_the_other_downloads_alone(self):
        self.use(FakeBucket([], list_error=OSError()))
        (self.dir / OTHER).write_bytes(b"x")
        self.assertEqual(self.names(), [OTHER])
        self.assertEqual(d.get_local_path(OTHER), self.dir / OTHER)

    def test_switched_off(self):
        b = self.use(FakeBucket([APP]))
        with mock.patch.object(d, "APPS_BUCKET", ""):
            self.assertIsNone(d.get_local_path(APP))
        self.assertEqual(b.listed, 0)


if __name__ == "__main__":
    unittest.main()
