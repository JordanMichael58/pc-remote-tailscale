"""Everything the dashboard and the phone can ask for, validated before anything reaches Windows."""
import math
from pathlib import Path

from . import VERSION, actions
from .keys import KEYS

BAD = "Bad request"
WRONG_TICKET = "This QR code has expired: scan the one on the PC again"


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _body(body) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, BAD)
    return body


def _num(v, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ApiError(400, BAD)
    return max(low, min(high, round(v)))


def _query_int(query: dict, name: str, default: int, low: int, high: int) -> int:
    raw = query.get(name, [str(default)])[0]
    try:
        return max(low, min(high, int(raw)))
    except ValueError:
        raise ApiError(400, BAD) from None


class Api:
    def __init__(self, *, win, network, pairing, actions_path: Path, port: int):
        self.win, self.network, self.pairing, self.actions_path, self.port = win, network, pairing, Path(actions_path), port
        self.run_action = actions.run  # tests put a stand-in here: no browser opens, no request leaves

    # --- the dashboard (this PC only) ---
    def pairing_info(self) -> dict:
        """Tailscale's state, and a fresh single-use ticket in a QR address on this PC's Tailscale address, or no QR
        at all while the tunnel is down."""
        ip, state = self.network.address()
        info = {"mode": self.network.mode, "online": bool(ip), "state": state, "phones": self.pairing.phones,
                "pairings": self.pairing.pairings}
        if ip:  # the ticket rides in the #fragment: the phone's browser never sends it, so it is in no log or history
            info.update(ip=ip, url=f"http://{ip}:{self.port}/remote#t={self.pairing.new_ticket()}",
                        seconds=self.pairing.ticket_s)
        return info

    def forget(self) -> dict:
        self.pairing.forget_all()
        return {"phones": 0}

    # --- the phone ---
    def pair(self, body) -> str:
        token = self.pairing.pair(_body(body).get("ticket"))
        if not token:
            raise ApiError(403, WRONG_TICKET)
        return token

    def state(self) -> dict:
        return {"monitors": self.win.monitors(), "stats": self.win.stats(), "version": VERSION,
                "actions": [{k: a[k] for k in ("id", "label", "kind")} for a in actions.load(self.actions_path)]}

    def frame(self, query: dict) -> bytes:
        """One JPEG of a monitor, at most w pixels wide (the phone asks for its own screen width)."""
        count = len(self.win.monitors())
        m = _query_int(query, "m", 0, 0, 99)
        if m >= count:
            raise ApiError(404, "No such monitor")
        return self.win.grab(m, max_w=_query_int(query, "w", 1280, 320, 2560), quality=_query_int(query, "q", 60, 20, 90))

    def key(self, body) -> None:
        name = _body(body).get("key")
        if not isinstance(name, str) or name not in KEYS:
            raise ApiError(400, BAD)
        self.win.send_chords(KEYS[name])

    def mouse(self, body) -> None:
        body = _body(body)
        move = "dx" in body or "dy" in body
        if not (move or "scroll" in body or "click" in body):
            raise ApiError(400, BAD)
        click = body.get("click")
        if "click" in body and click not in ("left", "right"):
            raise ApiError(400, BAD)
        dx, dy = (_num(body.get("dx", 0), -500, 500), _num(body.get("dy", 0), -500, 500)) if move else (0, 0)
        scroll = _num(body["scroll"], -20, 20) if "scroll" in body else 0
        if move:
            self.win.mouse_move(dx, dy)
        if scroll:
            self.win.mouse_scroll(scroll)
        if click:
            self.win.mouse_click(click)

    def text(self, body) -> None:
        text = _body(body).get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 500:
            raise ApiError(400, BAD)
        self.win.type_text(text)

    def action(self, body) -> dict:
        wanted = _body(body).get("id")
        found = next((a for a in actions.load(self.actions_path) if a["id"] == wanted), None)
        if not found:
            raise ApiError(404, "No such quick action")
        return self.run_action(found)
