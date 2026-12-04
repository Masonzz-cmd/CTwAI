"""AutoDub Studio v2 Desktop Launcher (`pywebview` + embedded FastAPI on a free loopback port).

Starts the local FastAPI engine (`engine.main.create_app`) in a background thread
bound strictly to `127.0.0.1:<port>` (auto-falling back to a free ephemeral port
whenever the default port is busy), passes the exact resolved URL to the React UI,
and shuts down Uvicorn + SQLite cleanly when the `pywebview` window closes so no
zombie `python.exe` process remains holding a port on Windows 10/11.

Usage on Windows:
    python -m engine.desktop_launcher
    python -m engine.desktop_launcher --dev-url http://127.0.0.1:5173
"""

from __future__ import annotations

import argparse
import atexit
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from engine.main import DEFAULT_HOST, DEFAULT_PORT, create_app


def is_port_available(host: str, port: int) -> bool:
    """Return True if `(host, port)` can be bound cleanly on loopback."""
    if port <= 0 or port > 65535:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def find_free_loopback_port(host: str = DEFAULT_HOST) -> int:
    """Ask the OS for an available ephemeral TCP port on loopback."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def resolve_available_port(host: str = DEFAULT_HOST, preferred_port: int = DEFAULT_PORT) -> int:
    """Use `preferred_port` if free; otherwise automatically allocate a free loopback port."""
    if preferred_port > 0 and is_port_available(host, preferred_port):
        return preferred_port
    return find_free_loopback_port(host)


def wait_for_engine_ready(base_url: str, timeout_seconds: float = 15.0) -> bool:
    """Poll `/api/queue` until the local FastAPI server responds with HTTP 200."""
    deadline = time.monotonic() + timeout_seconds
    health_url = f"{base_url.rstrip('/')}/api/queue"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.15)
    return False


class DesktopBridge:
    """Safe JS <-> Python bridge exposed to `window.pywebview.api` for native file dialogs."""

    def __init__(self, api_base_url: str) -> None:
        self._api_base_url = api_base_url
        self._window: Any = None

    def bind_window(self, window: Any) -> None:
        """Attach the active pywebview window instance."""
        self._window = window

    def get_api_base(self) -> str:
        """Return the dynamically allocated FastAPI loopback base URL."""
        return self._api_base_url

    def pick_video_file(self) -> str | None:
        """Open a native file dialog to pick a source video path."""
        if self._window is None:
            return None
        import webview

        result = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=("Video Files (*.mp4;*.mkv;*.mov;*.avi;*.webm)", "All files (*.*)"),
        )
        if result and len(result) > 0:
            return str(Path(result[0]).resolve())
        return None

    def pick_logo_file(self) -> str | None:
        """Open a native file dialog to pick a PNG/WebP/JPG logo overlay image."""
        if self._window is None:
            return None
        import webview

        result = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=("Image Files (*.png;*.webp;*.jpg;*.jpeg)", "All files (*.*)"),
        )
        if result and len(result) > 0:
            return str(Path(result[0]).resolve())
        return None


class BackgroundUvicornThread:
    """Runs uvicorn programmatically in a background thread with guaranteed clean shutdown."""

    def __init__(self, app: Any, host: str, port: int) -> None:
        import uvicorn

        config = uvicorn.Config(
            app=app,
            host=host,
            port=port,
            reload=False,
            loop="asyncio",
            log_level="info",
            access_log=False,
            timeout_graceful_shutdown=3,
        )
        self.server = uvicorn.Server(config)
        # Never install OS signal handlers from a background thread on Windows
        self.server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        self._stop_lock = threading.Lock()
        self._stopped = False
        self.thread = threading.Thread(
            target=self._run_server,
            name="autodub-fastapi-server",
            daemon=True,
        )

    def _run_server(self) -> None:
        """Execute uvicorn inside its own thread-local ProactorEventLoop on Windows."""
        self.server.run()

    def start(self) -> None:
        """Launch the background FastAPI server thread."""
        self.thread.start()

    def stop(self, timeout_seconds: float = 5.0) -> None:
        """Signal uvicorn to exit cleanly, escalate to force_exit if needed, and join thread."""
        with self._stop_lock:
            if self._stopped:
                return
            self._stopped = True

        self.server.should_exit = True
        if self.thread.is_alive():
            self.thread.join(timeout=timeout_seconds)

        if self.thread.is_alive():
            self.server.force_exit = True
            self.thread.join(timeout=2.0)


def build_ui_url(api_base_url: str, dev_url: str | None) -> str:
    """Construct the initial WebView URL, always passing `?api=<api_base_url>` for React."""
    normalized_api = api_base_url.rstrip("/")
    base_target = dev_url if dev_url else f"{normalized_api}/"
    parsed = urllib.parse.urlsplit(base_target)
    query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    filtered = [(k, v) for k, v in query_pairs if k != "api"]
    filtered.append(("api", normalized_api))
    new_query = urllib.parse.urlencode(filtered)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path or "/", new_query, parsed.fragment)
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the AutoDub Studio desktop launcher."""
    parser = argparse.ArgumentParser(
        prog="autodub-desktop",
        description="Launch AutoDub Studio Desktop UI (pywebview + local FastAPI engine).",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Loopback host for FastAPI (default: {DEFAULT_HOST}).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=(
            f"Preferred TCP port for FastAPI (default: {DEFAULT_PORT}; "
            "automatically switches to a free port if busy, or pass 0 for ephemeral)."
        ),
    )
    parser.add_argument(
        "--dev-url",
        default=None,
        help="Optional Vite dev server URL (e.g. http://127.0.0.1:5173) instead of dist build.",
    )
    parser.add_argument(
        "--dist-dir",
        default=None,
        help="Override path to built apps/desktop/dist directory.",
    )
    parser.add_argument(
        "--workspaces-dir",
        default=None,
        help="Override workspaces directory path.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable pywebview developer tools inspector.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Start embedded FastAPI on an available port and open the pywebview desktop window."""
    args = parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    dist_dir = (
        Path(args.dist_dir).resolve()
        if args.dist_dir
        else (repo_root / "apps" / "desktop" / "dist")
    )
    workspaces_dir = Path(args.workspaces_dir).resolve() if args.workspaces_dir else None

    if not args.dev_url and not (dist_dir / "index.html").is_file():
        print(
            f"[AutoDub Studio] Khong tim thay ban build UI tai: {dist_dir / 'index.html'}\n"
            "Hay chay lenh build giao dien truoc:\n"
            "  .\\scripts\\windows_bootstrap.ps1",
            file=sys.stderr,
        )
        return 2

    try:
        import webview
    except ImportError:
        print(
            "[AutoDub Studio] Thieu thu vien 'pywebview'. Cai dat bang lenh:\n"
            '  pip install -e ".[desktop]"',
            file=sys.stderr,
        )
        return 3

    port = resolve_available_port(args.host, args.port)
    if args.port > 0 and port != args.port:
        print(
            f"[AutoDub Studio] Cong {args.port} dang ban; tu dong chuyen sang cong trong {port}.",
            file=sys.stderr,
        )

    api_base_url = f"http://{args.host}:{port}"
    os.environ["AUTODUB_HOST"] = args.host
    os.environ["AUTODUB_PORT"] = str(port)

    fastapi_app = create_app(
        workspaces_root=workspaces_dir,
        auto_start_worker=True,
        parallel_jobs=1,
        static_dir=None if args.dev_url else dist_dir,
    )
    server_runner = BackgroundUvicornThread(fastapi_app, host=args.host, port=port)
    atexit.register(server_runner.stop)
    server_runner.start()

    try:
        if not wait_for_engine_ready(api_base_url, timeout_seconds=15.0):
            print(
                f"[AutoDub Studio] FastAPI khong san sang tai {api_base_url} sau 15 giay.",
                file=sys.stderr,
            )
            return 1

        target_url = build_ui_url(api_base_url, args.dev_url)
        bridge = DesktopBridge(api_base_url)
        window = webview.create_window(
            title="AutoDub Studio",
            url=target_url,
            width=1440,
            height=900,
            min_size=(1120, 700),
            resizable=True,
            js_api=bridge,
        )
        bridge.bind_window(window)

        def _on_window_closed() -> None:
            server_runner.stop()

        if hasattr(window, "events") and hasattr(window.events, "closed"):
            window.events.closed += _on_window_closed

        gui_backend = "edgechromium" if sys.platform == "win32" else None
        webview.start(debug=args.debug, gui=gui_backend)
        return 0
    finally:
        server_runner.stop()


if __name__ == "__main__":
    raise SystemExit(main())
