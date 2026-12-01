"""A pretend Windows PC for the tests: it records input instead of sending it, and has two monitors."""

FRAME = b"\xff\xd8fake-jpeg\xff\xd9"


class FakeWin:
    def __init__(self):
        self.calls: list[tuple] = []
        self.vpn: str | None = "100.64.0.1"
        self.state: str | None = "Running"
        self.screens = [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True},
                        {"x": 1920, "y": 0, "w": 2560, "h": 1440, "primary": False}]

    def send_chords(self, chords):
        self.calls.append(("send_chords", [list(c) for c in chords]))

    def type_text(self, text):
        self.calls.append(("type_text", text))

    def mouse_move(self, dx, dy):
        self.calls.append(("mouse_move", dx, dy))

    def mouse_click(self, button):
        self.calls.append(("mouse_click", button))

    def mouse_scroll(self, dy):
        self.calls.append(("mouse_scroll", dy))

    def monitors(self):
        return list(self.screens)

    def grab(self, index, *, max_w=1280, quality=60):
        self.calls.append(("grab", index, max_w, quality))
        return FRAME

    def stats(self):
        return {"cpu": 12, "ram": 40, "ram_total_gb": 16.0}

    def tailscale(self):
        return self.vpn, self.state

    def vpn_ip(self):
        return self.vpn
