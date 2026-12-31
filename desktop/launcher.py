"""Shared launcher of the desktop apps (KaryoAI, Balsuraksha).

The app holds the service's React pages only. Every analysis runs on the TANUH server: the app passes the pages' API
calls on to it. There are no model files in the app.

    python -m desktop.karyoai                                   open the app
    python -m desktop.karyoai --browser                         use the default browser instead of a window
    python -m desktop.karyoai --selftest out.json               check the app without a window, exit 0 / 1
    python -m desktop.karyoai --selftest out.json --image x.png the same, and analyse this image on the server

TANUH_API_URL=http://127.0.0.1:9000 uses another server (tests, staging). Plain http is accepted for this computer only.
"""
import argparse
import hmac
import http.client
import http.server
import json
import logging
import mimetypes
import os
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Callable

VERSION = "1.0.0"
SERVER = "https://dpi.tanuh.ai"
FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parents[1])
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
MAX_BODY = 120 * 1024 * 1024    # four photos of 25 MB; the server has its own, lower limits per file
SERVER_TIMEOUT_S = 300
BROWSER_IDLE_S = 180            # browsers slow down timers of background tabs to one per minute
USAGE = "/session-logger/log"   # the platform's usage counter, called by the pages with the service name only
log = logging.getLogger("desktop")


@dataclass
class DesktopApp:
    slug: str                                   # file names
    title: str
    prefix: str                                 # path of the service on the server, e.g. /malnutrition
    ui: Path                                    # vite build output
    analyse: Callable[["Client", Path], dict]   # for --selftest --image


# ---------------------------------------------------------------- the TANUH server
def server_address() -> str:
    address = os.environ.get("TANUH_API_URL", SERVER).rstrip("/")
    parts = urllib.parse.urlsplit(address)
    if parts.scheme == "https" and parts.hostname or parts.scheme == "http" and parts.hostname in LOOPBACK:
        return address
    raise ValueError("TANUH_API_URL must be an https address")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """The API may answer a download with a signed link to the bucket. Follow nothing else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method() == "GET" and newurl.startswith("https://storage.googleapis.com/"):
            return urllib.request.Request(newurl, headers={"User-Agent": req.get_header("User-agent")})
        return None


class Upstream:
    """Sends one request to the server. Uses the system's proxy settings and certificates."""

    PASS = ("content-type", "content-disposition", "retry-after")

    def __init__(self, app: DesktopApp):
        self.base = server_address()
        context = ssl.create_default_context()
        try:
            import certifi
            context.load_verify_locations(certifi.where())      # Linux: the packed Python does not know the system's store
        except ImportError:
            pass
        handlers = [_Redirects, urllib.request.HTTPSHandler(context=context)]
        if urllib.parse.urlsplit(self.base).hostname in LOOPBACK:
            handlers.append(urllib.request.ProxyHandler({}))
        self.opener = urllib.request.build_opener(*handlers)
        self.agent = f"TANUH-{app.slug}-desktop/{VERSION}"

    def send(self, method: str, target: str, body, content_type):
        """(status, headers, bytes). Status 502 or 504 with a message when the server cannot be reached."""
        headers = {"User-Agent": self.agent, "Accept": "application/json, */*"}
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(self.base + target, data=body, headers=headers, method=method)
        try:
            try:
                response = self.opener.open(request, timeout=SERVER_TIMEOUT_S)
            except urllib.error.HTTPError as error:             # an answer of the server, for the page to show
                response = error
            with response:
                kept = {k: v for k, v in response.headers.items() if k.lower() in self.PASS}
                return response.status, kept, response.read()
        except (OSError, http.client.HTTPException) as exc:
            reason = getattr(exc, "reason", exc)
            log.warning("server not reached (%s: %s)", type(exc).__name__, type(reason).__name__)
            late = isinstance(reason, TimeoutError)
            text = ("The TANUH server took too long to answer. Try again later." if late else
                    "The TANUH server could not be reached. Check your internet connection and try again.")
            return 504 if late else 502, {"Content-Type": "application/json"}, json.dumps({"detail": text, "error": text}).encode()


# ---------------------------------------------------------------- local page server
class Handler(http.server.BaseHTTPRequestHandler):
    """The React page at /, the API calls passed on. Every request needs the cookie that only the start address (with
    this run's key) hands out, and the exact Host, so that other programs' web pages cannot use the app."""

    protocol_version = "HTTP/1.1"
    timeout = 120
    CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
           "script-src 'self' 'unsafe-inline' 'unsafe-eval'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
           "frame-ancestors 'none'")

    def do_GET(self):
        self.answer(None)

    def do_DELETE(self):
        self.answer(None)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.close_connection = True
            text = "The upload is too large." if length > MAX_BODY else "Length required."
            return self.reply(413 if length > MAX_BODY else 411, json.dumps({"detail": text, "error": text}).encode(), "application/json")
        self.answer(self.rfile.read(length))

    def reply(self, status, data=b"", kind="text/plain; charset=utf-8", headers=None):
        self.send_response(status)
        fields = {"Content-Type": kind, "Cache-Control": "no-store", "Content-Security-Policy": self.CSP,
                  "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", **(headers or {})}
        if status != 204:
            fields["Content-Length"] = str(len(data))
        for name, value in fields.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def answer(self, body):
        service = self.server.service
        path, _, query = self.path.partition("?")
        if self.headers.get("Host") != f"127.0.0.1:{service.port}":
            return self.reply(403, b"Forbidden")
        given = urllib.parse.parse_qs(query).get("key", [""])[0]
        if path == "/" and given and hmac.compare_digest(given.encode(), service.key.encode()):
            return self.reply(303, headers={"Location": "/", "Set-Cookie":
                                            f"{service.cookie}={service.key}; HttpOnly; Path=/; SameSite=Strict"})
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get(service.cookie)
        except CookieError:
            cookie = None
        if cookie is None or not hmac.compare_digest(cookie.value.encode(), service.key.encode()):
            return self.reply(403, b"Open this page from the desktop app.")

        api = service.app.prefix + "/api/v1/"
        if path.startswith(api):
            if not re.fullmatch(r"[\w./-]+", path) or ".." in path or not re.fullmatch(r"[\w=&.-]*", query):
                return self.reply(404, b"Not found")
            status, headers, data = service.upstream.send(self.command, self.path, body, self.headers.get("Content-Type"))
            kind = headers.pop("Content-Type", headers.pop("content-type", "application/octet-stream"))
            return self.reply(status, data, kind, headers)
        if path == USAGE and self.command == "POST":
            status, _, _ = service.upstream.send("POST", USAGE, body, "application/json")
            return self.reply(204 if status < 400 else status)
        if self.command != "GET":
            return self.reply(405, b"Not allowed")
        if path in ("/", "/index.html"):
            page = (service.app.ui / "index.html").read_text(encoding="utf-8")
            page = page.replace("</head>", '  <script src="desktop.js"></script>\n</head>', 1)
            return self.reply(200, page.encode(), "text/html; charset=utf-8")
        if path == "/desktop.js":
            return self.reply(200, b"window.TANUH_DESKTOP = true;\n"
                              b"setInterval(() => fetch('/desktop/ping', { cache: 'no-store' }).catch(() => {}), 10000);\n",
                              "text/javascript; charset=utf-8")
        if path == "/desktop/ping":
            service.last_ping = time.monotonic()
            return self.reply(204)
        file = (service.app.ui / urllib.parse.unquote(path).lstrip("/")).resolve()
        if not file.is_relative_to(service.app.ui.resolve()) or not file.is_file():
            return self.reply(404, b"Not found")
        kind = "text/javascript" if file.suffix == ".js" else mimetypes.guess_type(file.name)[0]    # Windows' registry can be wrong
        self.reply(200, file.read_bytes(), kind or "application/octet-stream")

    def log_message(self, *args):
        pass


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):          # a closed window ends its connections: not an error
            log.exception("request failed")


class Service:
    def __init__(self, app: DesktopApp, port: int = 0):
        self.app, self.upstream = app, Upstream(app)
        self.key = secrets.token_urlsafe(32)
        self.server = _Server(("127.0.0.1", port), Handler)
        self.server.service = self
        self.port = self.server.server_address[1]
        self.cookie = f"tanuh_{self.port}"
        self.last_ping = time.monotonic()
        threading.Thread(target=self.server.serve_forever, name="pages", daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?key={self.key}"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Client:
    """Small HTTP client for this app's own pages and API calls (save dialog, self-test)."""

    def __init__(self, service: Service):
        self.service = service

    def request(self, method: str, path: str, body: bytes = None, headers: dict = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.service.port, timeout=900)
        try:
            connection.request(method, path, body, {"Cookie": f"{self.service.cookie}={self.service.key}",
                                                    **(headers or {})})
            response = connection.getresponse()
            return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read()
        finally:
            connection.close()

    def json(self, method: str, path: str, body=None):
        raw = None if body is None else json.dumps(body).encode()
        status, _, data = self.request(method, path, raw, {"Content-Type": "application/json"})
        if status >= 400:
            raise RuntimeError(f"{method} {path}: HTTP {status} {data[:300]!r}")
        return json.loads(data)

    def upload(self, path: str, files) -> dict:
        """files: [(field, file name, bytes)]"""
        boundary = secrets.token_hex(16)
        body = b""
        for field, name, data in files:
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                     "Content-Type: application/octet-stream\r\n\r\n").encode() + data + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        status, _, data = self.request("POST", path, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        if status >= 400:
            raise RuntimeError(f"POST {path}: HTTP {status} {data[:300]!r}")
        return json.loads(data)


# ---------------------------------------------------------------- window
class Bridge:
    """What the React page may call in window mode: save one download with the system's Save dialog."""

    def __init__(self, app: DesktopApp):
        self._app, self._client, self._window = app, None, None

    def save(self, path, fallback):
        try:
            if not isinstance(path, str) or not re.fullmatch(re.escape(self._app.prefix) + r"/api/v1/[\w./-]+", path) \
                    or ".." in path:
                return {"error": "Unknown download."}
            status, headers, data = self._client.request("GET", path)
            if status != 200:
                try:
                    body = json.loads(data)
                except ValueError:
                    body = {}
                return {"error": body.get("detail") or body.get("error") or f"Download failed (HTTP {status}).",
                        "status": status}
            found = re.search(r'filename="([^"]+)"', headers.get("content-disposition", ""))
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", found.group(1) if found else str(fallback or "download"))
            target = self._ask(name)
            if not target:
                return {"saved": False}
            Path(target).write_bytes(data)
            return {"saved": True}
        except Exception as exc:
            log.error("save failed (%s)", type(exc).__name__)
            return {"error": "The file could not be saved. Choose another folder and try again."}

    def _ask(self, name: str):
        import webview
        kind = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        folder = Path.home() / "Downloads"
        chosen = self._window.create_file_dialog(kind, directory=str(folder) if folder.is_dir() else "", save_filename=name)
        return chosen[0] if isinstance(chosen, (tuple, list)) and chosen else chosen


def _use_spare_libraries() -> None:
    """Minimal Linux systems lack some graphics libraries. Use the packed copy of exactly those (see app.spec)."""
    import ctypes
    missing = []
    for spare in sorted((ROOT / "spare_libs").glob("*/*.so*")):
        try:
            ctypes.CDLL(spare.name)
        except OSError:
            missing.append(spare)
            os.environ["LD_LIBRARY_PATH"] = f"{os.environ.get('LD_LIBRARY_PATH', '')}:{spare.parent}".strip(":")    # Qt's helper process
    while missing:                                      # some need others of the list: repeat while there is progress
        left = []
        for spare in missing:
            try:
                ctypes.CDLL(str(spare), mode=ctypes.RTLD_GLOBAL)
                log.info("using the packed %s", spare.name)
            except OSError as exc:
                left.append(spare)
                reason = exc
        if len(left) == len(missing):
            log.warning("could not load %s (%s)", ", ".join(f.name for f in left), reason)
            break
        missing = left


def _prepare_linux_window() -> None:
    """Qt's browser component stops the app where the system does not let it build its sandbox (Ubuntu 24.04 and later,
    root). It only ever shows our own local page, so it may run without one there."""
    def flag(path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return None
    if flag("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == "1" \
            or flag("/proc/sys/kernel/unprivileged_userns_clone") == "0" or os.geteuid() == 0:
        os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"


def _run_window(app: DesktopApp, service: Service) -> bool:
    """True when a window was shown and closed. False when no window can be opened on this computer."""
    try:
        if sys.platform.startswith("linux"):
            _prepare_linux_window()
        import webview
        bridge = Bridge(app)
        window = webview.create_window(f"{app.title} - TANUH", url=service.url, width=1360, height=880, min_size=(900, 600),
                                       js_api=bridge)
        bridge._window, bridge._client = window, Client(service)
        shown = threading.Event()
        webview.start(shown.set, private_mode=True, gui="qt" if sys.platform.startswith("linux") else None)
        return shown.is_set()
    except Exception:
        log.exception("no window available, using the browser")
        return False


def _system_environment() -> None:
    """The browser must start with the system's libraries, not with the ones packed into this app."""
    for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_STYLE_OVERRIDE"):
        os.environ.pop(name, None)
        if os.environ.get(name + "_ORIG"):
            os.environ[name] = os.environ[name + "_ORIG"]


def _run_browser(service: Service) -> None:
    import webbrowser
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        _system_environment()
    webbrowser.open(service.url)
    print("Running in your browser. The app stops about three minutes after the page is closed, or press Ctrl+C.")
    service.last_ping = time.monotonic()
    try:
        while time.monotonic() - service.last_ping < BROWSER_IDLE_S:
            time.sleep(2)
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------- entry point
def _log_folder(slug: str) -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Logs"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "TANUH" / slug


def _setup_logging(slug: str) -> None:
    """One log file, replaced at every start. File names, images and values are never logged."""
    handlers = [logging.StreamHandler()] if sys.stderr else []
    try:
        folder = _log_folder(slug)
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(folder / "app.log", mode="w", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s", handlers=handlers)


def _selftest(app: DesktopApp, service: Service, args) -> int:
    report = {"app": app.slug, "version": VERSION, "server": service.upstream.base, "ok": False}
    try:
        client = Client(service)
        status, _, page = client.request("GET", "/")
        if status != 200 or b"desktop.js" not in page:
            raise RuntimeError("the page is not served")
        for asset in re.findall(rb'(?:src|href)="\./(assets/[^"]+)"', page):
            if client.request("GET", "/" + asset.decode())[0] != 200:
                raise RuntimeError(f"{asset.decode()} is missing")
        connection = http.client.HTTPConnection("127.0.0.1", service.port, timeout=10)
        connection.request("GET", app.prefix + "/api/v1/status")
        if connection.getresponse().status != 403:
            raise RuntimeError("the app answers without the key")
        connection.close()
        report["server_status"] = client.request("GET", app.prefix + "/api/v1/status")[0]      # for information
        if args.image:
            started = time.perf_counter()
            report["result"] = app.analyse(client, args.image)
            report["analysis_s"] = round(time.perf_counter() - started, 1)
        report["ok"] = True
    except Exception as exc:
        log.exception("self-test failed")
        report["error"] = f"{type(exc).__name__}: {exc}"
    Path(args.selftest).write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0 if report["ok"] else 1


def main(app: DesktopApp) -> None:
    parser = argparse.ArgumentParser(prog=app.slug, description=f"{app.title} desktop app")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--browser", action="store_true", help="use the default browser instead of a window")
    parser.add_argument("--port", type=int, default=0, help="local port (default: any free one)")
    parser.add_argument("--selftest", metavar="OUT.json", help="check the app without a window, then exit")
    parser.add_argument("--image", type=Path, help="with --selftest: also analyse this image on the server")
    args = parser.parse_args()

    _setup_logging(app.slug)
    if sys.stdout is None:                              # windowed .exe: libraries still print
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    code = 0
    try:
        if sys.platform.startswith("linux"):
            _use_spare_libraries()
        service = Service(app, args.port)
        if args.selftest:
            code = _selftest(app, service, args)
        elif args.browser or not _run_window(app, service):
            _run_browser(service)
        service.stop()
    except Exception:
        log.exception("the app stopped")
        code = 1
    log.info("closed")
    sys.stdout.flush()
    os._exit(code)                                      # a request that is still waiting must not keep the app alive
