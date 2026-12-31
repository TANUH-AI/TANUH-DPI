"""Tests of the desktop layer against a small stand-in for the TANUH server. No window, no internet.

    python -m unittest desktop.tests.test_desktop -v          (from the repository root)
"""
import http.client
import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from desktop import launcher


class FakeServer(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.seen.append((self.command, self.path, dict(self.headers.items()), body))
        if self.path.endswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/stolen")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        status = 429 if self.path.endswith("/busy") else 200
        data = b'{"detail": "busy"}' if status == 429 else b"service"
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Disposition", 'attachment; filename="a:b.json"')
        self.send_header("Set-Cookie", "x=1")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET

    def log_message(self, *args):
        pass


class DesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.folder = tempfile.TemporaryDirectory()
        ui = Path(cls.folder.name, "ui")
        ui.mkdir()
        (ui / "index.html").write_text("<html><head></head><body>page</body></html>", encoding="utf-8")
        (ui / "a.js").write_text("1", encoding="utf-8")
        Path(cls.folder.name, "secret.txt").write_text("secret", encoding="utf-8")
        cls.app = launcher.DesktopApp("Test", "Test", "/svc", ui, None)
        with mock.patch.dict(os.environ, TANUH_API_URL=f"http://127.0.0.1:{cls.server.server_address[1]}"):
            cls.service = launcher.Service(cls.app)
        cls.client = launcher.Client(cls.service)

    @classmethod
    def tearDownClass(cls):
        cls.service.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.folder.cleanup()

    def setUp(self):
        FakeServer.seen.clear()

    def raw(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.service.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        response.read()
        return response

    def test_key_is_needed(self):
        for path in ("/", "/svc/api/v1/status", "/desktop.js", "/desktop/ping", "/?key=wrong", "/?key=%C3%A9"):
            self.assertEqual(self.raw(path).status, 403, path)
        self.assertEqual(FakeServer.seen, [])

    def test_start_address_sets_a_strict_cookie(self):
        response = self.raw(f"/?key={self.service.key}")
        self.assertEqual((response.status, response.getheader("Location")), (303, "/"))
        cookie = response.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)

    def test_other_host_names_are_refused(self):
        self.assertEqual(self.raw(f"/?key={self.service.key}", {"Host": "evil.example"}).status, 403)

    def test_page_and_files(self):
        status, headers, page = self.client.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'<script src="desktop.js">', page)
        self.assertIn("connect-src 'self'", headers["content-security-policy"])
        self.assertEqual(self.client.request("GET", "/a.js")[1]["content-type"], "text/javascript")
        for path in ("/nothing.js", "/../secret.txt", "/%2e%2e/secret.txt", "/..%5csecret.txt"):
            self.assertEqual(self.client.request("GET", path)[0], 404, path)

    def test_api_call_is_passed_on_without_the_local_key(self):
        status, headers, data = self.client.request("POST", "/svc/api/v1/jobs?view=summary", b"image",
                                                    {"Content-Type": "multipart/form-data; boundary=x"})
        self.assertEqual((status, data), (200, b"service"))
        self.assertIn("a:b.json", headers["content-disposition"])
        self.assertNotIn("set-cookie", headers)
        method, path, sent, body = FakeServer.seen[0]
        self.assertEqual((method, path, body), ("POST", "/svc/api/v1/jobs?view=summary", b"image"))
        self.assertEqual(sent["Content-Type"], "multipart/form-data; boundary=x")
        self.assertNotIn(self.service.key, str(sent))

    def test_errors_of_the_server_reach_the_page(self):
        self.assertEqual(self.client.request("GET", "/svc/api/v1/busy")[::2], (429, b'{"detail": "busy"}'))
        self.assertEqual(self.client.request("GET", "/svc/api/v1/redirect")[0], 302)       # not followed
        self.assertEqual(len(FakeServer.seen), 2)

    def test_only_the_services_own_api_is_passed_on(self):
        for path in ("/other/api/v1/a", "/svc/admin", "/svc/api/v1/../../x", "/svc/api/v1/%2e%2e/x", "/session-logger/log"):
            self.assertIn(self.client.request("GET", path)[0], (404, 405), path)
        self.assertEqual(FakeServer.seen, [])
        self.assertEqual(self.client.request("POST", "/session-logger/log", b"{}")[0], 204)

    def test_no_connection_gives_a_clear_message(self):
        with mock.patch.object(self.service.upstream, "base", "http://127.0.0.1:1"), self.assertLogs("desktop", "WARNING"):
            status, _, data = self.client.request("GET", "/svc/api/v1/status")
        self.assertEqual(status, 502)
        self.assertIn("internet connection", json.loads(data)["detail"])

    def test_too_large_upload_is_refused(self):
        with mock.patch.object(launcher, "MAX_BODY", 3):
            self.assertEqual(self.client.request("POST", "/svc/api/v1/jobs", b"1234")[0], 413)
        self.assertEqual(FakeServer.seen, [])

    def test_server_address(self):
        for bad in ("http://example.org", "ftp://127.0.0.1", "example.org"):
            with mock.patch.dict(os.environ, TANUH_API_URL=bad), self.assertRaises(ValueError):
                launcher.server_address()
        with mock.patch.dict(os.environ):
            os.environ.pop("TANUH_API_URL", None)
            self.assertEqual(launcher.server_address(), "https://dpi.tanuh.ai")

    def bridge(self, target):
        bridge = launcher.Bridge(self.app)
        bridge._client, bridge._ask = self.client, mock.Mock(return_value=target)
        return bridge

    def test_save(self):
        target = Path(self.folder.name, "out.json")
        bridge = self.bridge(str(target))
        self.assertEqual(bridge.save("/svc/api/v1/files/a.json", "x"), {"saved": True})
        self.assertEqual(target.read_bytes(), b"service")
        bridge._ask.assert_called_once_with("a_b.json")
        self.assertEqual(self.bridge(None).save("/svc/api/v1/files/a.json", "x"), {"saved": False})
        self.assertEqual(self.bridge("x").save("/svc/api/v1/busy", "x"), {"error": "busy", "status": 429})
        for path in ("http://example.org/a", "/other/api/v1/a", "/svc/api/v1/../../x", "/svc/api/v1/a?b", None):
            self.assertIn("error", self.bridge("x").save(path, "x"), path)


if __name__ == "__main__":
    unittest.main()
