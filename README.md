# PC Remote (Tailscale)

Watch and control your Windows PC from your phone's browser, **only through [Tailscale](https://tailscale.com)**.
Made for keeping an eye on an AI agent while it works (View only), and taking over when it needs you (Take control).

- Live screen of any monitor, with the mouse pointer drawn in, and a full-screen mode.
- **View only** by default: nothing you touch reaches the PC.
- **Take control**: the screen becomes a touchpad, plus Esc, Ctrl+C, Alt+Tab, Enter, Win+D, typing, arrows, media
  and volume keys, and your own quick-action buttons.
- **🔊 Sound**: hear the PC's sound on the phone (music, videos, an agent's beep).
- CPU and RAM use at a glance.
- Pair a phone by scanning a QR code: no passwords, no accounts, no typing.
- One double-click on the Desktop starts it in a normal window; Ctrl+C or closing the window stops it.
- Python standard library only: nothing to `pip install`.

> Want it on your home Wi-Fi without Tailscale? See the sister project
> [pc-remote-lan](https://github.com/JordanMichael58/pc-remote-lan).

## Setup guide

### 1. What you need

- Windows 10 (version 2004 or newer) or Windows 11.
- Python 3.10 or newer. Get it from [python.org](https://www.python.org/downloads/windows/) or run
  `winget install Python.Python.3.13`.
- A free [Tailscale](https://tailscale.com) account, with Tailscale on the PC **and** on the phone.

### 2. Set up Tailscale

1. **On the PC:** install Tailscale from <https://tailscale.com/download/windows> and sign in.
   - Recommended: in the Tailscale icon by the clock, turn on **Preferences → Run unattended**, so it stays
     connected when you sign out of Windows.
   - Recommended: in the [admin console](https://login.tailscale.com/admin/machines), open the PC's **⋯** menu and
     choose **Disable key expiry**, so the PC doesn't drop off your tailnet after a few months.
2. **On the phone:** install the Tailscale app (App Store or Google Play) and sign in to the **same** Tailscale
   account. Keep the VPN on (Android: *Always-on VPN*; iPhone: *VPN On Demand* in the Tailscale app).
3. Check that both devices show up as connected: `tailscale status` on the PC, or the admin console.

### 3. Get PC Remote

Either clone it:

```powershell
git clone https://github.com/JordanMichael58/pc-remote-tailscale.git
```

or click **Code → Download ZIP** on GitHub and unpack it, for example into `Documents\pc-remote-tailscale`.

### 4. Put the icon on your Desktop

In the folder, run once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File make-shortcut.ps1
```

This puts **PC-Remote** on your real Desktop (also when Windows names it in your language or OneDrive moved it).
`-ExecutionPolicy Bypass` only applies to that one run.

### 5. Let the phone in through Windows Firewall (Tailscale only)

Run this once in **PowerShell as administrator**. It opens port 4970 to Tailscale addresses only:

```powershell
New-NetFirewallRule -DisplayName "PC Remote (Tailscale)" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 4970 -RemoteAddress 100.64.0.0/10 -Profile Any
```

(If you skip this, Windows may ask about Python the first time PC Remote starts; allowing it there works too.)

### 6. Start it and pair your phone

1. Double-click **PC-Remote** on the Desktop. A "PC Remote" window runs the server, and the dashboard opens in your
   browser at <http://127.0.0.1:4970>, with a QR code and "Tailscale connected".
2. Scan the QR code with the phone's camera (Tailscale on). The remote opens straight away.
3. Optional: add the page to the phone's home screen (Safari: **Share → Add to Home Screen**; Chrome:
   **⋮ → Add to Home screen**).

Each QR code pairs **one** phone, **once**, within **two minutes**; the dashboard shows a new one every few seconds.
To pair another phone, just scan again.

### 7. Stop it

Press **Ctrl+C** in the "PC Remote" window, or close it.

### Troubleshooting

| What you see | What to do |
|---|---|
| Dashboard says **VPN disconnected** | Tailscale isn't running or is signed out on the PC. Start it; the QR code comes back by itself. |
| "Route check only" next to the address | Tailscale's command line wasn't found, so PC Remote can't ask whether you're signed in. Reinstall Tailscale or add it to `PATH`. |
| The phone can't open the page | Turn Tailscale on in the phone, check that both devices are in the same tailnet, and add the firewall rule from step 5. |
| "This QR code has expired" | Scan the code that's on the dashboard now. |
| "No access" on the phone | It isn't coming through Tailscale (for example it's on the home Wi-Fi with Tailscale off). |
| A second double-click does nothing new | PC Remote is already running; the dashboard tab just opens again. |

## On the phone

- **Live screen**: pick a monitor at the top when there are several. Frames pause while the phone's screen is off.
- **⛶ Full screen**: the PC's screen fills the phone (sideways and without browser bars where the phone allows it;
  iPhone keeps Safari's bars). View only / Control and ✕ float on top; the phone's back gesture leaves it too.
- **👁 View only** (the default each time): only watching. Pinch to zoom.
- **🔊 Sound** (top of the page): tap to hear what the PC plays, about 150 ms behind; tap again to stop. It works in
  View only too, since listening sends nothing to the PC. Mono, 24 kHz, about 48 KB/s while something plays and
  almost nothing when the PC is quiet. The PC's own speakers keep playing; turn them down on the PC if you like.
- **✋ Take control**: drag to move the mouse, tap to click, two fingers to scroll or right-click. The key and
  media buttons, the text field and the quick actions work only in this mode.

## Quick actions

`actions.json` lists your own buttons. It's read again on every refresh, so edits show without a restart:

```json
[
  {"id": "app-status", "label": "App status", "kind": "check", "url": "http://127.0.0.1:8080/health"},
  {"id": "app-open", "label": "Open app", "kind": "open", "url": "http://127.0.0.1:8080/"}
]
```

- `check` asks the address and shows "up (200)" or "not answering". Only the status, never the page.
- `open` opens the address in the PC's default browser.

Only `http`/`https` addresses are accepted. The phone sends the button's id only, never a URL or a command, so a
paired phone can do only what this file on the PC lists.

## How it's protected

- The server listens on **127.0.0.1** (the dashboard) and on **the PC's Tailscale address** (`100.x.y.z`, for the
  phone), only while Tailscale says `Running`. It never listens on `0.0.0.0` or the LAN address. A watcher follows the
  address every 5 seconds.
- Any request that comes from neither this PC nor `100.64.0.0/10` gets **403**, even with a valid cookie: home
  Wi-Fi, other VPNs, the internet.
- The QR code carries a **single-use ticket, valid 120 seconds**, after the `#`, so it never reaches a server log or
  the browser history. The phone trades it once for an HttpOnly, SameSite=Strict cookie, and every pairing spends all
  shown tickets.
- Only the PC itself can create tickets or press **Forget all phones** on the dashboard.
- The Host header must be an IP address (no DNS rebinding), and every POST needs a matching Origin and a JSON body.
- Traffic is encrypted end to end by Tailscale's WireGuard tunnel.

## For developers

| Path | What it is |
|---|---|
| `pc_remote.py` | The entry point (`--port`, `--data`, `--no-browser`). |
| `pcremote/auth.py` | Address ranges, Host/Origin checks, QR tickets and paired phones. |
| `pcremote/network.py` | The Tailscale network: the PC's address on it and who belongs to it. |
| `pcremote/server.py` | The HTTP server and the listener that follows the Tailscale address. |
| `pcremote/api.py` | Everything the dashboard and the phone can ask for, validated. |
| `pcremote/audio.py` | The PC's sound: Windows' loopback of the default speakers (WASAPI), mono 16-bit, streamed to the phone. |
| `pcremote/win.py` | Windows via ctypes: SendInput, screen capture (GDI + GDI+ JPEG), CPU/RAM, Tailscale. |
| `web/` | The dashboard and the phone page (plain HTML, CSS and JavaScript). |
| `data/paired.json` | Paired phones, as hashes of their tokens (not in git). |
| `tools/make_icon.py` | Draws `pc-remote.ico` and `web/icon.png`. |

Tests (they never press a key or move the mouse; the Windows-only ones capture the screen and read stats):

```powershell
py -3 -m unittest discover -s tests -t .
```

```powershell
node --test "tests/js/*.test.mjs"
```

## License

[MIT](LICENSE). `web/qrcode.js` is qrcode-generator by Kazuhiko Arase, also MIT.
