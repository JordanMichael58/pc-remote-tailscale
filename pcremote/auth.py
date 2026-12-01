"""Who may talk to the server: address ranges, Host/Origin checks and phone pairing by a single-use QR ticket.
Which network phones may come from is network.py's."""
import hashlib
import ipaddress
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

COOKIE = "pcr"
TICKET_S = 120
# Tailscale's addresses (its CGNAT range and its IPv6 prefix): the only network a phone may come from. No LAN, no WAN.
TAILNET = ipaddress.ip_network("100.64.0.0/10")
_VPN = [TAILNET, ipaddress.ip_network("fd7a:115c:a1e0::/48")]
_LOCAL = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128")]


def _addr(ip: str):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return a.ipv4_mapped if getattr(a, "ipv4_mapped", None) else a


def _in(ip: str, nets) -> bool:
    a = _addr(ip)
    return a is not None and any(a.version == n.version and a in n for n in nets)


def is_vpn(ip: str) -> bool:
    return _in(ip, _VPN)


def is_local(ip: str) -> bool:
    return _in(ip, _LOCAL)


def host_ok(host: str | None) -> bool:
    """Only an IP address or localhost: a DNS-rebinding site would send its own name (and pass origin_ok)."""
    try:
        name = urlsplit("//" + (host or "")).hostname
    except ValueError:
        return False
    return bool(name) and (name == "localhost" or _addr(name) is not None)


def origin_ok(origin: str | None, host: str | None) -> bool:
    return bool(origin and host and origin == "http://" + host)


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Pairing:
    """The dashboard asks for a ticket each time it shows the QR code; a phone trades it once for a device token."""

    def __init__(self, path: Path, *, clock=time.monotonic, max_phones: int = 8, ticket_s: float = TICKET_S):
        self.path = Path(path)
        self.max_phones, self.clock, self.ticket_s = max_phones, clock, ticket_s
        self.lock = threading.Lock()
        try:
            self.tokens = list(json.loads(self.path.read_text(encoding="utf-8"))["tokens"])
        except (OSError, ValueError, KeyError, TypeError):
            self.tokens = []
        # Live tickets → expiry. More than one: the dashboard refreshes its QR before the shown ticket runs out, and a
        # phone that scanned just before the refresh must still get in.
        self.tickets: dict[str, float] = {}
        self.pairings = 0  # goes up on every pairing, so the dashboard can say "phone paired"

    def new_ticket(self) -> str:
        with self.lock:
            now = self.clock()
            self.tickets = {t: end for t, end in self.tickets.items() if end > now}
            ticket = secrets.token_urlsafe(32)
            self.tickets[ticket] = now + self.ticket_s
            return ticket

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"tokens": self.tokens}), encoding="utf-8")
        os.replace(tmp, self.path)

    def pair(self, ticket) -> str | None:
        """A live ticket → a new device token, and every ticket is spent (a photo of the QR code is worthless).
        Anything else → None. No lockout: a 256-bit ticket can't be guessed, and a wrong one burns nothing."""
        with self.lock:
            now = self.clock()
            given = ticket.encode("utf-8") if isinstance(ticket, str) else b""
            if not any(end > now and secrets.compare_digest(given, t.encode()) for t, end in self.tickets.items()):
                return None
            self.tickets.clear()
            token = secrets.token_urlsafe(32)
            self.tokens = (self.tokens + [_sha(token)])[-self.max_phones:]
            self._save()
            self.pairings += 1
            return token

    def valid(self, token: str | None) -> bool:
        return bool(token) and _sha(token) in self.tokens

    def forget_all(self) -> None:
        """Every paired phone out, every shown QR code dead: the PC's owner revokes from the dashboard."""
        with self.lock:
            self.tokens, self.tickets = [], {}
            self._save()

    @property
    def phones(self) -> int:
        return len(self.tokens)
