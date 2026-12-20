"""Zero-prerequisite standalone launcher for ReOrder (desktop & single-process mode)."""

from __future__ import annotations

import argparse
import getpass
import http.client
import ipaddress
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import uvicorn

from app.paths import ensure_data_dirs, get_data_dir, get_logs_dir

APP_NAME = "ReOrder — Stock Replenishment"
APP_VERSION = "1.0.0"
WINDOWS_MUTEX_NAME = "ReOrder_SingleInstance"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
GRACEFUL_SHUTDOWN_TIMEOUT = 1
_ERROR_ALREADY_EXISTS = 183
_LOG_MAX_BYTES = 5 * 1024 * 1024
_LOG_BACKUP_COUNT = 3

logger = logging.getLogger("reorder.launcher")


def _is_truthy(raw: str | None, default: bool = False) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _is_unspecified_host(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def _probe_host_for(bind_host: str) -> str:
    if _is_unspecified_host(bind_host):
        return "127.0.0.1"
    if bind_host == "::1":
        return "::1"
    return bind_host


def _format_url_host(host: str) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def parse_port(raw: str | int | None, default: int = DEFAULT_PORT) -> int:
    """Parse and validate a TCP port in 1..65535."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default
    try:
        port = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid port value: {raw!r}") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"Port must be between 1 and 65535 (got {port})")
    return port


def build_local_cors_origins(port: int) -> str:
    """Return local loopback CORS origins matching the bound port."""
    return f"http://127.0.0.1:{port},http://localhost:{port}"


def configure_environment(
    host: str,
    port: int,
    *,
    data_dir: str | None = None,
    app_dir: str | None = None,
) -> None:
    """Set standalone defaults before importing `app.db` / `app.main`."""
    if data_dir:
        os.environ["REORDER_DATA_DIR"] = str(Path(data_dir).expanduser().resolve())
    if app_dir:
        os.environ["REORDER_APP_DIR"] = str(Path(app_dir).expanduser().resolve())

    os.environ.setdefault("SERVE_FRONTEND", "true")
    os.environ.setdefault("CORS_ORIGINS", build_local_cors_origins(port))
    os.environ.setdefault("COOKIE_SECURE", "false")

    if _is_unspecified_host(host):
        logger.warning(
            "ReOrder is binding to %s (LAN mode). Only use on a trusted private network "
            "or behind a TLS reverse proxy with COOKIE_SECURE=true. Add http://<LAN-IP>:%d "
            "to CORS_ORIGINS if accessing from other hosts. See SECURITY.md.",
            host,
            port,
        )


def configure_logging(logs_dir: Path) -> Path:
    """Configure rotating file logging under `<REORDER_DATA_DIR>/logs/reorder.log`."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "reorder.log"
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=_LOG_MAX_BYTES,
        backupCount=_LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    # Reset launcher handlers so repeated invocations in tests do not duplicate lines.
    for existing in list(logger.handlers):
        logger.removeHandler(existing)
        try:
            existing.close()
        except OSError:
            pass

    logger.setLevel(logging.INFO)
    logger.addHandler(file_handler)
    logger.propagate = False

    if sys.stderr is not None:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    return log_path


class SingleInstanceGuard:
    """
    Cross-platform single-instance lock:
      - Windows: named mutex `ReOrder_SingleInstance` matching Inno Setup `AppMutex`
      - POSIX: non-blocking `fcntl.flock` on `<data_dir>/.reorder.lock`
    """

    def __init__(self, data_dir: Path, mutex_name: str = WINDOWS_MUTEX_NAME) -> None:
        self.data_dir = data_dir
        self.mutex_name = mutex_name
        self.lock_path = data_dir / ".reorder.lock"
        self._win_handle: int | None = None
        self._posix_fd: int | None = None
        self._acquired = False

    def acquire(self) -> bool:
        if self._acquired:
            return True
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            return self._acquire_windows()
        return self._acquire_posix()

    def _acquire_windows(self) -> bool:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool

        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_err = ctypes.get_last_error()
        if not handle:
            logger.warning("Failed to create Windows mutex %s (error=%d)", self.mutex_name, last_err)
            return True
        if last_err == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._win_handle = int(handle)
        self._acquired = True
        return True

    def _acquire_posix(self) -> bool:
        import fcntl

        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        except OSError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        self._posix_fd = fd
        self._acquired = True
        return True

    def release(self) -> None:
        if not self._acquired:
            return
        self._acquired = False
        if sys.platform == "win32" and self._win_handle is not None:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_bool
            kernel32.CloseHandle(self._win_handle)
            self._win_handle = None
        if self._posix_fd is not None:
            try:
                import fcntl

                fcntl.flock(self._posix_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._posix_fd)
            except OSError:
                pass
            self._posix_fd = None

    def __enter__(self) -> SingleInstanceGuard:
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.release()


def check_existing_health(host: str, port: int, timeout: float = 1.0) -> bool:
    """Return True if an active ReOrder server responds 200 {"status": "ok"} on /api/health."""
    probe_host = _probe_host_for(host)
    conn: http.client.HTTPConnection | None = None
    try:
        conn = http.client.HTTPConnection(probe_host, port, timeout=timeout)
        conn.request("GET", "/api/health")
        resp = conn.getresponse()
        body = resp.read(256)
        if resp.status != 200:
            return False
        parsed = json.loads(body.decode("utf-8", errors="ignore"))
        return isinstance(parsed, dict) and parsed.get("status") == "ok"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass


def is_port_listening(host: str, port: int, timeout: float = 0.4) -> bool:
    """Return True if a TCP service is already accepting connections on host:port."""
    probe_host = _probe_host_for(host)
    try:
        with socket.create_connection((probe_host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_health(
    host: str,
    port: int,
    *,
    timeout: float = 15.0,
    interval: float = 0.15,
    stop_event: threading.Event | None = None,
) -> bool:
    """Poll GET /api/health until the server responds healthy or timeout/stop fires."""
    deadline = time.monotonic() + max(0.1, timeout)
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return False
        if check_existing_health(host, port, timeout=1.0):
            return True
        if stop_event is not None:
            if stop_event.wait(interval):
                return False
        else:
            time.sleep(interval)
    return False


def _prompt_interactive_admin(db_session: Any) -> bool:
    from app.auth import create_user

    print("\n=== ReOrder First-Run Admin Setup ===", flush=True)
    print("No user accounts exist yet. Create your administrator account:", flush=True)
    for _ in range(3):
        try:
            username = input("Admin username: ").strip()
            if not username:
                print("Username must not be empty.", flush=True)
                continue
            password = getpass.getpass("Admin password: ")
            confirm = getpass.getpass("Confirm password: ")
            if password != confirm:
                print("Passwords do not match. Please try again.", flush=True)
                continue
            user = create_user(db_session, username, password, is_admin=True, is_active=True)
            print(f"Created admin user '{user.username}'.", flush=True)
            return True
        except ValueError as exc:
            print(f"Invalid input: {exc}", flush=True)
        except (EOFError, KeyboardInterrupt):
            print("\nAdmin setup cancelled.", flush=True)
            return False
    return False


def ensure_first_run_admin(
    *,
    headless: bool = False,
    input_fn: Callable[[str], str] | None = None,
    getpass_fn: Callable[[str], str] | None = None,
) -> bool:
    """
    Ensure DB is initialized and bootstrap an initial admin when configured via
    ADMIN_USERNAME/ADMIN_PASSWORD (#87) or interactive TTY.

    Never creates hardcoded/default accounts and never persists plaintext passwords.
    Returns True if at least one user account exists after execution.
    """
    import app.db as db_module
    from app.auth import create_user, ensure_initial_admin, list_users

    db_module.init_db()
    ensure_initial_admin()

    with db_module.SessionLocal() as db:
        if list_users(db):
            return True

        if input_fn is not None and getpass_fn is not None:
            username = input_fn("Admin username: ").strip()
            password = getpass_fn("Admin password: ")
            confirm = getpass_fn("Confirm password: ")
            if password != confirm:
                raise ValueError("Passwords do not match")
            create_user(db, username, password, is_admin=True, is_active=True)
            return True

        if not headless and sys.stdin is not None and sys.stdin.isatty():
            return _prompt_interactive_admin(db)

        logger.warning(
            "No user accounts exist and no ADMIN_USERNAME/ADMIN_PASSWORD provided. "
            "Set ADMIN_USERNAME and ADMIN_PASSWORD before first launch, or run "
            "`python -m app.manage_users create <username> --admin` (or `ReOrder.exe --manage-users create <username> --admin`)."
        )
        return False


def build_uvicorn_config(asgi_app: Any, host: str, port: int) -> uvicorn.Config:
    """Create a production single-process uvicorn.Config with prompt SSE shutdown."""
    return uvicorn.Config(
        asgi_app,
        host=host,
        port=port,
        log_level="info",
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_TIMEOUT,
        reload=False,
        access_log=False,
        log_config=None,
    )


def _open_browser_when_ready(
    host: str,
    port: int,
    url: str,
    stop_event: threading.Event,
) -> None:
    if wait_for_health(host, port, timeout=15.0, interval=0.15, stop_event=stop_event):
        if not stop_event.is_set():
            logger.info("Opening ReOrder in default browser: %s", url)
            try:
                webbrowser.open(url)
            except Exception:
                logger.exception("Failed to open browser automatically for %s", url)


def _install_stop_handlers(
    stop_event: threading.Event,
    on_signal: Callable[[], None],
) -> None:
    def _handle_signal(_signum: int, _frame: Any) -> None:
        on_signal()
        stop_event.set()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass


def _start_stop_watcher(
    stop_event: threading.Event,
    stop_file: Path | None,
    trigger_shutdown: Callable[[], None],
) -> threading.Thread:
    def _watch() -> None:
        while not stop_event.is_set():
            if stop_file is not None and stop_file.exists():
                logger.info("Stop signal file detected (%s); shutting down gracefully.", stop_file)
                stop_event.set()
                trigger_shutdown()
                return
            stop_event.wait(0.15)
        trigger_shutdown()

    thread = threading.Thread(target=_watch, name="reorder-stop-watcher", daemon=True)
    thread.start()
    return thread


def _install_windows_console_handler(
    stop_event: threading.Event,
    trigger_shutdown: Callable[[], None],
) -> Any:
    """Keep a reference to the Win32 console control handler so close events shut down cleanly."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        def _handler(ctrl_type: int) -> bool:
            if ctrl_type in (0, 1, 2, 5, 6):
                logger.info("Received Windows console event %d; shutting down gracefully.", ctrl_type)
                stop_event.set()
                trigger_shutdown()
                return True
            return False

        callback = handler_type(_handler)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetConsoleCtrlHandler.argtypes = [handler_type, ctypes.c_bool]
        kernel32.SetConsoleCtrlHandler.restype = ctypes.c_bool
        kernel32.SetConsoleCtrlHandler(callback, True)
        return callback
    except Exception:
        return None


def _announce_existing_instance(url: str, *, open_browser: bool) -> None:
    msg = f"ReOrder is already running at {url}"
    logger.info("%s", msg)
    if sys.stdout is not None:
        print(msg, flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            logger.exception("Failed to open existing ReOrder URL: %s", url)


def run_server(
    host: str,
    port: int,
    *,
    headless: bool = False,
    open_browser: bool = True,
    data_dir: str | None = None,
    app_dir: str | None = None,
    stop_file: Path | None = None,
    stop_event: threading.Event | None = None,
) -> int:
    """Run ReOrder standalone server with single-instance lock, health polling, and clean SSE shutdown."""
    if data_dir:
        os.environ["REORDER_DATA_DIR"] = str(Path(data_dir).expanduser().resolve())
    if app_dir:
        os.environ["REORDER_APP_DIR"] = str(Path(app_dir).expanduser().resolve())
    resolved_data_dir = ensure_data_dirs(get_data_dir())
    configure_logging(get_logs_dir(resolved_data_dir))
    configure_environment(host, port)

    display_host = _format_url_host(_probe_host_for(host))
    url = f"http://{display_host}:{port}/"
    should_open_browser = open_browser and not headless

    guard = SingleInstanceGuard(resolved_data_dir)
    if not guard.acquire():
        _announce_existing_instance(url, open_browser=should_open_browser)
        return 0

    try:
        if is_port_listening(host, port):
            if check_existing_health(host, port):
                _announce_existing_instance(url, open_browser=should_open_browser)
                return 0
            err = (
                f"Port {port} on {host} is already in use by another application. "
                f"Set REORDER_PORT or pass --port <number> to choose a free port."
            )
            logger.error("%s", err)
            if sys.stderr is not None:
                print(f"Error: {err}", file=sys.stderr, flush=True)
            return 1

        ensure_first_run_admin(headless=headless)

        import app.main as main_module
        from app.session_store import session_store

        config = build_uvicorn_config(main_module.app, host, port)
        server = uvicorn.Server(config)
        # Signal handlers are installed explicitly below so signals and --stop-file share one path.
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        local_stop = stop_event if stop_event is not None else threading.Event()

        def _mark_exit() -> None:
            server.should_exit = True

        def _trigger_shutdown() -> None:
            server.should_exit = True
            session_store.close_all_subscribers()

        _install_stop_handlers(local_stop, _mark_exit)
        _win_ctrl_ref = _install_windows_console_handler(local_stop, _trigger_shutdown)
        _watcher = _start_stop_watcher(local_stop, stop_file, _trigger_shutdown)

        if should_open_browser:
            threading.Thread(
                target=_open_browser_when_ready,
                args=(host, port, url, local_stop),
                name="reorder-browser-open",
                daemon=True,
            ).start()

        logger.info("%s v%s starting at %s (data_dir=%s)", APP_NAME, APP_VERSION, url, resolved_data_dir)
        if sys.stdout is not None and not headless:
            print(f"{APP_NAME} running at {url} — Press Ctrl+C to stop.", flush=True)

        try:
            server.run()
        except OSError as exc:
            logger.error("Failed to bind %s:%d: %s", host, port, exc)
            if sys.stderr is not None:
                print(f"Error: failed to bind {host}:{port}: {exc}", file=sys.stderr, flush=True)
            return 1
        finally:
            local_stop.set()
            session_store.close_all_subscribers()
            _ = (_win_ctrl_ref, _watcher)

        logger.info("ReOrder stopped cleanly.")
        return 0
    finally:
        guard.release()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ReOrder",
        description=f"{APP_NAME} standalone launcher",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("REORDER_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST,
        help="Host interface to bind (default: REORDER_HOST or 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        default=os.environ.get("REORDER_PORT", str(DEFAULT_PORT)),
        help="TCP port to bind (default: REORDER_PORT or 8000)",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Disable browser launch and interactive prompts (for CI/background runs)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the system default browser automatically",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Override writable data directory (sets REORDER_DATA_DIR)",
    )
    parser.add_argument(
        "--app-dir",
        default=None,
        help="Override read-only app/bundle directory (sets REORDER_APP_DIR)",
    )
    parser.add_argument(
        "--stop-file",
        default=None,
        help="Optional sentinel file path; when created, triggers graceful shutdown",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print version and exit",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    if "--manage-users" in raw_argv:
        idx = raw_argv.index("--manage-users")
        pre_args = raw_argv[:idx]
        user_args = raw_argv[idx + 1 :]
        if pre_args:
            pre_parsed = build_parser().parse_args(pre_args)
            if pre_parsed.data_dir:
                os.environ["REORDER_DATA_DIR"] = str(Path(pre_parsed.data_dir).expanduser().resolve())
            if pre_parsed.app_dir:
                os.environ["REORDER_APP_DIR"] = str(Path(pre_parsed.app_dir).expanduser().resolve())
        from app.manage_users import main as manage_users_main

        return manage_users_main(user_args)

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    try:
        port = parse_port(args.port)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    open_browser_env = _is_truthy(os.environ.get("REORDER_OPEN_BROWSER"), default=True)
    open_browser = open_browser_env and not args.no_browser and not args.headless
    stop_file = Path(args.stop_file).expanduser().resolve() if args.stop_file else None

    return run_server(
        host=args.host.strip() or DEFAULT_HOST,
        port=port,
        headless=bool(args.headless),
        open_browser=open_browser,
        data_dir=args.data_dir,
        app_dir=args.app_dir,
        stop_file=stop_file,
    )


if __name__ == "__main__":
    raise SystemExit(main())
