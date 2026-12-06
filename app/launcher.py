"""Single-command launcher that starts the server (if not already running) and opens the browser."""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
import webbrowser

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}/"


def is_server_running() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}api/health", timeout=1.0) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def open_browser_when_ready() -> None:
    for _ in range(40):
        if is_server_running():
            webbrowser.open(URL)
            return
        time.sleep(0.2)


def main() -> None:
    if is_server_running():
        print("Court Stenographer is already running. Opening in your browser...")
        webbrowser.open(URL)
        return

    print("=" * 60)
    print("  Court Stenographer Assistant is starting...")
    print(f"  Opening: {URL}")
    print("  Keep this window open (or minimized) while working.")
    print("  Close this window when you are done for the day.")
    print("=" * 60)

    threading.Thread(target=open_browser_when_ready, daemon=True).start()

    from .main import run_server

    run_server(host=HOST, port=PORT)


if __name__ == "__main__":
    main()
