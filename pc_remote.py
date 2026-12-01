"""PC Remote (Tailscale): `python pc_remote.py` runs the server in this terminal and opens the dashboard (QR code,
Tailscale state) in a normal browser tab on http://127.0.0.1:4970. Ctrl+C, or closing the terminal, stops it.
Phones come through Tailscale only: from anywhere, never from the LAN or the internet."""
import argparse
import logging
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

from pcremote.api import Api
from pcremote.auth import Pairing
from pcremote.network import Tailscale
from pcremote.server import VpnListener, make_server

ROOT = Path(__file__).resolve().parent


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="pc_remote", description="Control this PC from your phone, only through Tailscale.")
    p.add_argument("--port", type=int, default=Tailscale.port)
    p.add_argument("--data", type=Path, default=ROOT / "data", help="where paired phones are kept (default ./data)")
    p.add_argument("--no-browser", action="store_true", help="do not open the dashboard tab")
    return p.parse_args(argv)


def build(args, win=None):
    """The 127.0.0.1 server (dashboard) and the watcher that serves phones on the Tailscale address only."""
    if win is None:
        from pcremote.win import Win  # Windows only; tests hand in a stand-in
        win = Win()
    network = Tailscale(win)
    api = Api(win=win, network=network, pairing=Pairing(args.data / "paired.json"), actions_path=ROOT / "actions.json",
              port=args.port)
    srv = make_server(api, root=ROOT, port=args.port)
    api.port = srv.server_address[1]  # the QR address carries the port really bound
    return srv, VpnListener(srv, lambda: network.address()[0])


def main(argv=None) -> int:
    args = parse_args(argv)
    url = f"http://127.0.0.1:{args.port}/"
    try:
        srv, vpn = build(args)
    except OSError as e:  # the port is taken: most likely PC Remote already runs, so show that one
        print(f"PC Remote could not use port {args.port} ({e}). It is probably running already: opening {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    watcher = threading.Thread(target=vpn.run, daemon=True)
    watcher.start()
    print(f"PC Remote is running. Dashboard: {url}\nScan the QR code there with your phone, with Tailscale on.\n"
          "Ctrl+C or closing this window stops it.\n", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Stopping PC Remote ...")
    finally:
        vpn.stopped.set()
        watcher.join(timeout=5)  # run() closes the phone listener on its way out
        srv.server_close()
    print("Stopped.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # started by a double-click: keep the window open long enough to read why
        traceback.print_exc()
        if sys.stdin and sys.stdin.isatty():
            input("Press Enter to close.")
        sys.exit(1)
