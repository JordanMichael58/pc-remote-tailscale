"""The HTTP server: the dashboard on 127.0.0.1, the phone remote through the VPN only, the API and the screen frames."""
import json
import logging
import queue
import socketserver
import struct
import sys
import threading
import time
from functools import partial
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import auth
from .api import BAD, ApiError
from .audio import Loopback

log = logging.getLogger(__name__)

MAX_BODY = 65536
DRAIN = 1 << 20  # read (and drop) a too-big body up to this size, so the client sees 413 instead of a reset
DENIED, MISSING = "No access", "Not found"
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
COOKIE_ATTRS = "Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon", ".svg": "image/svg+xml",
         ".txt": "text/plain; charset=utf-8"}
QUIET = ("/api/frame", "/api/state", "/api/pairing")  # polled all the time: no log line each

# path → (who, call). who: "private" = this PC or any phone through the VPN, "local" = this PC,
# "token" = this PC or a paired phone. Nothing else gets past the gate in do_GET/do_POST.
POSTS = {
    "/api/key": ("token", lambda a, b: a.key(b)),
    "/api/mouse": ("token", lambda a, b: a.mouse(b)),
    "/api/text": ("token", lambda a, b: a.text(b)),
    "/api/action": ("token", lambda a, b: a.action(b)),
    "/api/forget": ("local", lambda a, b: a.forget()),
}


def safe_join(root: Path, rel: str) -> Path | None:
    base = Path(root).resolve()
    rel = unquote(rel)
    if "\x00" in rel:
        return None
    p = (base / rel.lstrip("/\\")).resolve()
    return p if base in p.parents else None


class Handler(BaseHTTPRequestHandler):
    server_version = "PCRemote"
    sys_version = ""

    def client_ip(self) -> str:
        return self.client_address[0]

    def log_message(self, fmt, *args):
        if not self.path.startswith(QUIET):
            log.info("%s %s", self.client_ip(), fmt % args)

    # --- who ---
    def _token(self):
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            return None
        m = jar.get(auth.COOKIE)
        return m.value if m else None

    def _allowed(self, who: str) -> bool:
        if who == "private" or auth.is_local(self.client_ip()):
            return True
        return who == "token" and self.server.api.pairing.valid(self._token())

    # --- answers ---
    def _send(self, status: int, body: bytes, ctype: str, headers=()) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")  # no other site may embed a frame of the screen
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data, headers=()) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", [("Cache-Control", "no-store"), *headers])

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _file(self, path: Path | None) -> None:
        if path is None or not path.is_file():
            return self._error(404, MISSING)
        ctype = TYPES.get(path.suffix.lower(), "application/octet-stream")
        self._send(200, path.read_bytes(), ctype, [("Cache-Control", "no-cache")])

    def _guarded(self, fn) -> None:
        try:
            fn()
        except ConnectionError:  # the phone hung up mid-answer (a frame it no longer wants)
            self.close_connection = True
        except ApiError as e:
            self._error(e.status, e.message)
        except Exception:
            log.exception("request %s failed", self.path)
            self._error(500, "Something went wrong")

    def _audio(self) -> None:
        """The PC's sound (audio.py) as one long answer: pieces of [length: uint32 LE][rate: uint32 LE][16-bit mono
        PCM]. While nothing plays, an empty piece every second shows whether the phone is still there; a phone that
        is unpaired meanwhile is cut off."""
        loopback, ip, token = self.server.loopback, self.client_ip(), self._token()
        q = loopback.listen()
        self.close_connection = True
        try:
            self.send_response(200)
            for k, v in (("Content-Type", "application/octet-stream"), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Resource-Policy", "same-origin")):
                self.send_header(k, v)
            self.end_headers()
            checked = time.monotonic()
            while not loopback.error:
                try:
                    rate, pcm = q.get(timeout=1)
                except queue.Empty:
                    rate, pcm = 0, b""
                self.wfile.write(struct.pack("<II", len(pcm), rate) + pcm)
                self.wfile.flush()
                if time.monotonic() - checked > 2:
                    checked = time.monotonic()
                    if not (auth.is_local(ip) or self.server.api.pairing.valid(token)):
                        return
        finally:
            loopback.leave(q)

    # --- requests ---
    def _gate(self) -> bool:
        """The source-IP gate on every request: this PC (the dashboard) or a phone through Tailscale, else 403. Then
        pairing decides what a phone may do."""
        ip = self.client_ip()
        if (auth.is_local(ip) or self.server.api.network.allows(ip)) and auth.host_ok(self.headers.get("Host")):
            return True
        self._error(403, DENIED)
        return False

    def do_GET(self):
        if not self._gate():
            return
        url = urlsplit(self.path)
        path, query, api, web = url.path, parse_qs(url.query), self.server.api, self.server.root / "web"
        routes = {
            "/": ("local", lambda: self._file(web / "dashboard.html")),
            "/remote": ("private", lambda: self._file(web / "remote.html")),
            "/health": ("private", lambda: self._send(200, b"ok", TYPES[".txt"])),
            "/api/pairing": ("local", lambda: self._json(200, api.pairing_info())),
            "/api/state": ("token", lambda: self._json(200, api.state())),
            "/api/frame": ("token", lambda: self._send(200, api.frame(query), "image/jpeg", [("Cache-Control", "no-store")])),
            "/api/audio": ("token", self._audio),
        }
        if path in routes:
            who, fn = routes[path]
        elif path.startswith("/web/"):
            who, fn = "private", partial(self._file, safe_join(web, path[len("/web/"):]))
        else:
            return self._error(404, MISSING)
        if not self._allowed(who):
            return self._error(403, DENIED)
        self._guarded(fn)

    def do_POST(self):
        # The body is read before any refusal (the gate too): Windows resets a socket closed with unread data, and
        # the client would see a broken connection instead of the 403.
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self.close_connection = True
            return self._error(400, BAD)
        if n > MAX_BODY:
            if n <= DRAIN:
                self.rfile.read(n)
            self.close_connection = True
            return self._error(413, "Request too large")
        raw = self.rfile.read(n)
        if not self._gate():
            return
        path = urlsplit(self.path).path
        if path != "/api/pair" and path not in POSTS:
            return self._error(404, MISSING)
        if not auth.origin_ok(self.headers.get("Origin"), self.headers.get("Host")):
            return self._error(403, DENIED)
        if not self._allowed("private" if path == "/api/pair" else POSTS[path][0]):
            return self._error(403, DENIED)
        if self.headers.get_content_type() != "application/json":
            return self._error(415, "Send JSON")
        try:
            body = json.loads(raw)
        except ValueError:
            return self._error(400, BAD)
        self._guarded(partial(self._post, path, body))

    def _post(self, path: str, body) -> None:
        api = self.server.api
        if path == "/api/pair":
            token = api.pair(body)
            return self._json(200, {"ok": True}, [("Set-Cookie", f"{auth.COOKIE}={token}; {COOKIE_ATTRS}")])
        out = POSTS[path][1](api, body)
        self._json(200, out if out is not None else {"ok": True})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"  # on Windows it would let a second copy share the port

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)  # skips HTTPServer's getfqdn(), which can stall on Windows
        self.server_name, self.server_port = self.server_address[:2]


def make_server(api, *, root: Path, host: str = "127.0.0.1", port: int = 4970, handler=Handler) -> Server:
    srv = Server((host, port), handler)
    srv.api, srv.root, srv.loopback = api, Path(root), Loopback()
    return srv


class VpnListener:
    """Serves the phones on this PC's Tailscale address (100.x), the same port and state as the 127.0.0.1 server,
    only while the tunnel is up. check() opens it when the address
    appears, closes it when it goes and moves it when it changes. Never 0.0.0.0, never the LAN address."""

    def __init__(self, main: Server, vpn_ip, *, every: float = 5.0, handler=Handler):
        self.main, self.vpn_ip, self.every, self.handler = main, vpn_ip, every, handler
        self.ip: str | None = None
        self.srv: Server | None = None
        self.stopped = threading.Event()

    def check(self) -> None:
        ip = self.vpn_ip()
        if ip == self.ip:
            return
        self.close()
        if not ip:
            return
        try:
            srv = Server((ip, self.main.server_address[1]), self.handler)
        except OSError as e:  # the adapter is not ready yet: the next check tries again
            log.warning("cannot listen on the phones' address %s: %s", ip, e)
            return
        srv.api, srv.root, srv.loopback = self.main.api, self.main.root, self.main.loopback
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.ip, self.srv = ip, srv
        log.info("phones can reach PC Remote on http://%s:%s/remote", ip, srv.server_address[1])

    def close(self) -> None:
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
            log.info("phone listener on %s closed", self.ip)
        self.ip, self.srv = None, None

    def run(self) -> None:
        while not self.stopped.is_set():
            try:
                self.check()
            except Exception:  # a bad check must not end the watcher: the phones would be locked out until a restart
                log.exception("VPN check failed")
            self.stopped.wait(self.every)
        self.close()
