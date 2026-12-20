"""Automated clean-machine Windows smoke test suite for the ReOrder installer.

Covers Required Test Cases #4-#7:
  4. Bundle audit & SHA256SUMS.txt verification
  5. Zero-prerequisite silent non-elevated install & isolated launch with sanitized PATH
     and REORDER_DATA_DIR containing spaces
  6. SPA routes + security headers, 401 auth checks, HttpOnly login, CSRF-protected
     uploads from examples/, cart item, dictionary override, SSE live stream, SQLite WAL,
     and zero writes inside the install directory
  7. Graceful stop with active SSE stream (<= 5s, exit code 0, zero orphan processes),
     in-place upgrade preserving all data across restart, and silent uninstall preserving
     REORDER_DATA_DIR
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "packaging" / "windows"))

from build_windows import audit_bundle  # noqa: E402

_STRIPPED_PATH_TOKENS = (
    "python",
    "node",
    "npm",
    "docker",
    "conda",
    "chocolatey",
    "pyinstaller",
    "venv",
    "nvm",
    "scripts",
)


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _sanitize_env(
    data_dir: Path, port: int, admin_user: str | None = None, admin_pass: str | None = None
) -> dict[str, str]:
    raw_path = os.environ.get("PATH", "")
    kept: list[str] = []
    for entry in raw_path.split(os.pathsep):
        cleaned = entry.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if any(tok in low for tok in _STRIPPED_PATH_TOKENS):
            continue
        kept.append(cleaned)
    if sys.platform == "win32" and not kept:
        win_dir = os.environ.get("SystemRoot", r"C:\Windows")
        kept = [str(Path(win_dir) / "System32"), win_dir]

    env = {
        "PATH": os.pathsep.join(kept),
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "WINDIR": os.environ.get("WINDIR", os.environ.get("SystemRoot", r"C:\Windows")),
        "TEMP": os.environ.get("TEMP", tempfile.gettempdir()),
        "TMP": os.environ.get("TMP", tempfile.gettempdir()),
        "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", str(data_dir.parent)),
        "USERPROFILE": os.environ.get("USERPROFILE", str(data_dir.parent)),
        "REORDER_DATA_DIR": str(data_dir),
        "REORDER_HOST": "127.0.0.1",
        "REORDER_PORT": str(port),
        "REORDER_OPEN_BROWSER": "false",
    }
    if admin_user is not None and admin_pass is not None:
        env["ADMIN_USERNAME"] = admin_user
        env["ADMIN_PASSWORD"] = admin_pass
    return env


def _verify_sha256sums(installer_path: Path, sums_path: Path) -> None:
    expected: dict[str, str] = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise AssertionError(f"Malformed SHA256SUMS line: {line!r}")
        digest, name = parts[0].lower(), parts[1].lstrip("*").strip()
        expected[name] = digest

    assert installer_path.name in expected, f"{installer_path.name} missing from {sums_path}"
    actual = hashlib.sha256(installer_path.read_bytes()).hexdigest().lower()
    assert actual == expected[installer_path.name], (
        f"Checksum mismatch for {installer_path.name}: expected {expected[installer_path.name]}, got {actual}"
    )
    print(f"[PASS] SHA-256 verified for {installer_path.name}: {actual}", flush=True)


def _http_request(
    port: int,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, str], list[str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        raw_body = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        set_cookies = [v for k, v in resp.getheaders() if k.lower() == "set-cookie"]
        return resp.status, resp_headers, set_cookies, raw_body
    finally:
        conn.close()


def _encode_multipart(files: list[tuple[str, str, bytes, str]]) -> tuple[bytes, str]:
    boundary = f"----ReOrderSmoke{secrets.token_hex(12)}"
    chunks: list[bytes] = []
    for field, filename, content, content_type in files:
        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode("utf-8"))
        chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("ascii"))
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for item in root.rglob("*"):
        if item.is_file():
            st = item.stat()
            snap[item.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return snap


def _wait_for_health(port: int, proc: subprocess.Popen[bytes], timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"ReOrder.exe exited prematurely with code {proc.returncode}")
        try:
            status, _headers, _cookies, body = _http_request(port, "GET", "/api/health", timeout=2.0)
            if status == 200 and json.loads(body.decode("utf-8")) == {"status": "ok"}:
                print('[PASS] GET /api/health -> 200 {"status": "ok"}', flush=True)
                return
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(0.2)
    raise AssertionError(f"GET /api/health did not succeed within {timeout}s")


def _assert_no_reorder_processes() -> None:
    if sys.platform != "win32":
        return
    res = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq ReOrder.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    )
    output = (res.stdout or "").strip()
    if "reorder.exe" in output.lower():
        raise AssertionError(f"Orphan ReOrder.exe process still running:\n{output}")


def _run_silent_install(installer_path: Path, install_dir: Path, log_path: Path) -> None:
    cmd = [
        str(installer_path),
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        f"/LOG={log_path}",
        f"/DIR={install_dir}",
    ]
    print(f"Installing silently: {' '.join(cmd)}", flush=True)
    res = subprocess.run(cmd, check=False, timeout=120)
    if res.returncode != 0:
        log_tail = log_path.read_text(encoding="utf-8", errors="ignore")[-4000:] if log_path.is_file() else ""
        raise AssertionError(f"Installer exited with code {res.returncode}\n{log_tail}")
    assert (install_dir / "ReOrder.exe").is_file(), f"Missing ReOrder.exe after install in {install_dir}"
    assert (install_dir / "unins000.exe").is_file(), f"Missing unins000.exe after install in {install_dir}"


def _run_silent_uninstall(install_dir: Path) -> None:
    uninstaller = install_dir / "unins000.exe"
    assert uninstaller.is_file(), f"Uninstaller missing: {uninstaller}"
    cmd = [str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
    print(f"Uninstalling silently: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=False, timeout=60)
    # Inno Setup uninstaller clones itself into %TEMP% and returns immediately; poll until binaries vanish.
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        if not (install_dir / "ReOrder.exe").exists():
            print("[PASS] Silent uninstall removed ReOrder.exe", flush=True)
            return
        time.sleep(0.25)
    raise AssertionError(f"ReOrder.exe still present in {install_dir} after silent uninstall timeout")


def _login(port: int, username: str, password: str) -> str:
    payload = json.dumps({"username": username, "password": password}).encode("utf-8")
    status, _headers, set_cookies, body = _http_request(
        port,
        "POST",
        "/api/auth/login",
        body=payload,
        headers={"Content-Type": "application/json", "X-Requested-With": "ReOrder"},
    )
    assert status == 200, f"Login failed ({status}): {body.decode('utf-8', errors='ignore')}"
    session_cookie_hdr = next((c for c in set_cookies if "reorder_session=" in c), None)
    assert session_cookie_hdr is not None, f"Missing reorder_session cookie in {set_cookies}"
    assert "httponly" in session_cookie_hdr.lower(), f"Session cookie missing HttpOnly: {session_cookie_hdr}"
    parsed = SimpleCookie()
    parsed.load(session_cookie_hdr)
    token = parsed["reorder_session"].value
    assert token, "Empty session token"
    return f"reorder_session={token}"


def _sample_cart_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "itemNo": item["itemNo"],
        "sku": item["itemNo"],
        "sourceItemNo": None,
        "isAlternative": False,
        "groupId": item.get("groupId"),
        "description": item["description"],
        "supplierRaw": item.get("supplier") or "Test Supplier",
        "cat": item.get("cat") or "GEN",
        "unitPrice": float(item.get("cost") or 10.0),
        "inStock": float(item.get("inStock") or 0.0),
        "averageSales": float(item.get("averageSales") or 1.0),
        "monthlySales": item.get("monthlySales") or [1],
        "outlierIndices": item.get("outlierIndices") or [],
        "margin": float(item.get("margin") or 20.0),
        "lastPurchased": item.get("lastPurchased") or "",
        "lastSold": item.get("lastSold") or "",
        "imageUrl": None,
        "orderedQty": 2,
        "calculatedRecommendedQty": int(item.get("recommendedQty") or 2),
    }


def _graceful_stop(proc: subprocess.Popen[bytes], stop_file: Path, timeout: float = 5.0) -> None:
    stop_file.write_text("stop\n", encoding="utf-8")
    start = time.monotonic()
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
        raise AssertionError(f"ReOrder.exe failed to exit gracefully within {timeout}s")
    elapsed = time.monotonic() - start
    assert rc == 0, f"Expected exit code 0 on graceful stop, got {rc}"
    _assert_no_reorder_processes()
    print(f"[PASS] Graceful stop completed in {elapsed:.2f}s (exit code 0, no orphans)", flush=True)


def run_smoke_tests(installer_path: Path, sums_path: Path, bundle_dir: Path | None) -> None:
    # Test #4: Checksum verification & bundle hygiene audit
    _verify_sha256sums(installer_path, sums_path)
    if bundle_dir is not None:
        violations = audit_bundle(bundle_dir, require_windows_dlls=(sys.platform == "win32"))
        assert not violations, "Bundle audit failed:\n" + "\n".join(f"  - {v}" for v in violations)
        print(f"[PASS] Bundle hygiene audit passed for {bundle_dir}", flush=True)

    admin_user = "smokeadmin"
    admin_pass = secrets.token_urlsafe(18)

    temp_root = Path(tempfile.mkdtemp(prefix="reorder-smoke-"))
    install_dir = temp_root / "Install Dir"
    data_dir = temp_root / "Jane Doe" / "ReOrder Data"
    install_log = temp_root / "install.log"
    upgrade_log = temp_root / "upgrade.log"
    stop_file = temp_root / "stop.signal"

    server_log_path = temp_root / "server.log"
    proc: subprocess.Popen[bytes] | None = None
    log_handle = None
    try:
        # Test #5: Silent non-elevated install + launch with sanitized PATH & spaced REORDER_DATA_DIR
        _run_silent_install(installer_path, install_dir, install_log)
        install_snapshot = _snapshot_tree(install_dir)

        port = _pick_free_port()
        env = _sanitize_env(data_dir, port, admin_user, admin_pass)
        exe_path = install_dir / "ReOrder.exe"
        log_handle = server_log_path.open("wb")
        proc = subprocess.Popen(
            [str(exe_path), "--headless", "--stop-file", str(stop_file)],
            cwd=str(install_dir),
            env=env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )
        _wait_for_health(port, proc, timeout=15.0)

        # Test #6: SPA routes, security headers, mandatory auth, CSRF uploads, cart, overrides, SSE, WAL
        for spa_route in ("/", "/login", "/checkout", "/orders/1"):
            status, headers, _cookies, body = _http_request(port, "GET", spa_route)
            assert status == 200, f"SPA route {spa_route} returned {status}"
            assert headers.get("x-content-type-options", "").lower() == "nosniff", (
                f"Missing nosniff header on {spa_route}: {headers}"
            )
            assert headers.get("x-frame-options", "").upper() == "DENY", (
                f"Missing DENY X-Frame-Options on {spa_route}: {headers}"
            )
            assert b"<html" in body.lower() or b"<!doctype" in body.lower(), f"Non-HTML response on {spa_route}"
        print("[PASS] SPA routes (/, /login, /checkout, /orders/1) return 200 with security headers", flush=True)

        for auth_route in ("/api/default", "/api/orders", "/api/events"):
            status, _headers, _cookies, _body = _http_request(port, "GET", auth_route)
            assert status == 401, f"Expected 401 for unauthenticated {auth_route}, got {status}"
        print("[PASS] Unauthenticated /api/default, /api/orders, /api/events return 401", flush=True)

        cookie_header = _login(port, admin_user, admin_pass)
        auth_headers = {"Cookie": cookie_header, "X-Requested-With": "ReOrder"}
        print("[PASS] Login succeeded with HttpOnly session cookie", flush=True)

        # Start SSE reader thread and verify `connected` and `cart_updated` events
        sse_connected = threading.Event()
        sse_cart_updated = threading.Event()
        sse_done = threading.Event()
        sse_errors: list[str] = []

        def _sse_reader() -> None:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15.0)
            try:
                conn.request("GET", "/api/events", headers={"Cookie": cookie_header})
                resp = conn.getresponse()
                if resp.status != 200:
                    sse_errors.append(f"SSE status {resp.status}")
                    return
                while True:
                    line_bytes = resp.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode("utf-8", errors="ignore").strip()
                    if "event: connected" in line:
                        sse_connected.set()
                    if '"cart_updated"' in line or "cart_updated" in line:
                        sse_cart_updated.set()
            except OSError as exc:
                if not stop_file.exists():
                    sse_errors.append(str(exc))
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
                sse_done.set()

        sse_thread = threading.Thread(target=_sse_reader, daemon=True)
        sse_thread.start()
        assert sse_connected.wait(timeout=5.0), f"SSE did not emit connected event (errors={sse_errors})"
        print("[PASS] SSE /api/events emitted connected event", flush=True)

        # Upload sample feeds from bundled _internal/examples/
        examples_dir = install_dir / "_internal" / "examples"
        xml_bytes = (examples_dir / "supplier-feed.sample.xml").read_bytes()
        csv_bytes = (examples_dir / "distributor-stocklist.sample.csv").read_bytes()
        stock_bytes = (examples_dir / "STOCKLEVELINFO.sample.txt").read_bytes()

        mp_feeds, mp_feeds_ct = _encode_multipart(
            [
                ("files", "supplier-feed.sample.xml", xml_bytes, "application/xml"),
                ("files", "distributor-stocklist.sample.csv", csv_bytes, "text/csv"),
            ]
        )
        status, _h, _c, body = _http_request(
            port,
            "POST",
            "/api/xml/upload",
            body=mp_feeds,
            headers={**auth_headers, "Content-Type": mp_feeds_ct},
        )
        assert status == 200, f"Feed upload failed ({status}): {body.decode('utf-8', errors='ignore')}"
        assert len(json.loads(body.decode("utf-8"))["feeds"]) == 2

        mp_stock, mp_stock_ct = _encode_multipart([("file", "STOCKLEVELINFO.sample.txt", stock_bytes, "text/plain")])
        status, _h, _c, body = _http_request(
            port,
            "POST",
            "/api/analyze?needs_order_only=false&include_xml=true",
            body=mp_stock,
            headers={**auth_headers, "Content-Type": mp_stock_ct},
        )
        assert status == 200, f"Stock analyze failed ({status}): {body.decode('utf-8', errors='ignore')}"
        analyzed_items = json.loads(body.decode("utf-8"))["items"]
        assert len(analyzed_items) >= 10
        chosen_item = analyzed_items[0]

        cart_payload = json.dumps({"items": [_sample_cart_item(chosen_item)]}).encode("utf-8")
        status, _h, _c, body = _http_request(
            port,
            "POST",
            "/api/cart/items",
            body=cart_payload,
            headers={**auth_headers, "Content-Type": "application/json"},
        )
        assert status == 200, f"Cart add failed ({status}): {body.decode('utf-8', errors='ignore')}"
        assert sse_cart_updated.wait(timeout=5.0), f"SSE did not emit cart_updated event (errors={sse_errors})"
        print("[PASS] Uploads, cart add, and SSE cart_updated succeeded", flush=True)

        # Save dictionary override via /api/grouping/never-group
        ng_payload = json.dumps({"itemNo": "SMP-MON24-LG", "otherItemNos": ["SMP-MON24-DL"]}).encode("utf-8")
        status, _h, _c, body = _http_request(
            port,
            "POST",
            "/api/grouping/never-group",
            body=ng_payload,
            headers={**auth_headers, "Content-Type": "application/json"},
        )
        assert status == 200, f"Dictionary override failed ({status}): {body.decode('utf-8', errors='ignore')}"

        # Verify writable files live solely in REORDER_DATA_DIR & SQLite WAL mode
        for rel in (
            "reorder.db",
            "feeds/supplier-feed.sample.xml",
            "feeds/distributor-stocklist.sample.csv",
            "dictionary_overrides.json",
            "active_stock.bin",
            "device_state.json",
            "logs/reorder.log",
        ):
            assert (data_dir / rel).is_file(), f"Missing expected data file: {data_dir / rel}"

        conn = sqlite3.connect(str(data_dir / "reorder.db"))
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        finally:
            conn.close()
        assert str(mode).lower() == "wal", f"Expected SQLite WAL mode, got {mode!r}"
        print("[PASS] Writable files present in spaced REORDER_DATA_DIR with SQLite WAL mode", flush=True)

        # Test #7a: Graceful stop while SSE stream is active
        _graceful_stop(proc, stop_file, timeout=5.0)
        proc = None
        if log_handle is not None:
            log_handle.close()
            log_handle = None
        assert sse_done.wait(timeout=3.0), "SSE reader thread did not terminate after graceful stop"

        after_snapshot = _snapshot_tree(install_dir)
        assert after_snapshot == install_snapshot, (
            "Install directory was modified during runtime! "
            f"Added={set(after_snapshot) - set(install_snapshot)}, "
            f"Removed={set(install_snapshot) - set(after_snapshot)}"
        )
        print("[PASS] Zero writable files created or modified inside install directory", flush=True)

        # Test #7b: In-place upgrade over existing install preserves all data across restart
        _run_silent_install(installer_path, install_dir, upgrade_log)
        stop_file.unlink(missing_ok=True)
        port2 = _pick_free_port()
        # Omit ADMIN_USERNAME / ADMIN_PASSWORD to prove persisted user survived upgrade.
        env2 = _sanitize_env(data_dir, port2)
        log_handle = server_log_path.open("ab")
        proc = subprocess.Popen(
            [str(exe_path), "--headless", "--stop-file", str(stop_file)],
            cwd=str(install_dir),
            env=env2,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )
        _wait_for_health(port2, proc, timeout=15.0)

        cookie_header2 = _login(port2, admin_user, admin_pass)
        auth_headers2 = {"Cookie": cookie_header2, "X-Requested-With": "ReOrder"}

        status, _h, _c, body = _http_request(port2, "GET", "/api/cart", headers=auth_headers2)
        assert status == 200
        cart_data = json.loads(body.decode("utf-8"))
        cart_skus = [it["itemNo"] for grp in cart_data.get("suppliers", []) for it in grp.get("items", [])]
        assert chosen_item["itemNo"] in cart_skus, f"Cart item lost across upgrade: {cart_data}"

        status, _h, _c, body = _http_request(port2, "GET", "/api/default", headers=auth_headers2)
        assert status == 200
        default_data = json.loads(body.decode("utf-8"))
        assert default_data.get("activeStockName") == "STOCKLEVELINFO.sample.txt"
        assert len(default_data.get("loadedFeeds", [])) == 2

        status, _h, _c, body = _http_request(port2, "GET", "/api/dictionary", headers=auth_headers2)
        assert status == 200
        never_group = json.loads(body.decode("utf-8")).get("neverGroup", [])
        assert any(sorted(pair) == ["SMP-MON24-DL", "SMP-MON24-LG"] for pair in never_group), (
            f"Dictionary override lost across upgrade: {never_group}"
        )
        print("[PASS] In-place upgrade preserved user, cart, stock, feeds, and dictionary override", flush=True)

        _graceful_stop(proc, stop_file, timeout=5.0)
        proc = None
        if log_handle is not None:
            log_handle.close()
            log_handle = None

        # Test #7c: Silent uninstall removes binaries while preserving REORDER_DATA_DIR
        _run_silent_uninstall(install_dir)
        for rel in ("reorder.db", "active_stock.bin", "dictionary_overrides.json", "feeds/supplier-feed.sample.xml"):
            assert (data_dir / rel).is_file(), f"Data file wiped on silent uninstall: {data_dir / rel}"
        print("[PASS] Silent uninstall preserved REORDER_DATA_DIR intact", flush=True)
    except BaseException:
        if log_handle is not None:
            try:
                log_handle.flush()
                log_handle.close()
            except OSError:
                pass
            log_handle = None
        if server_log_path.is_file():
            tail = server_log_path.read_text(encoding="utf-8", errors="ignore")[-4000:]
            if tail:
                print(f"\n--- Server log tail ---\n{tail}\n--- End server log ---", file=sys.stderr, flush=True)
        raise
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        if log_handle is not None:
            try:
                log_handle.close()
            except OSError:
                pass
        shutil.rmtree(temp_root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run clean-machine smoke tests on Windows installer")
    parser.add_argument("--installer", type=Path, required=True, help="Path to ReOrder-Setup-*.exe")
    parser.add_argument("--checksums", type=Path, required=True, help="Path to SHA256SUMS.txt")
    parser.add_argument("--bundle-dir", type=Path, default=None, help="Optional staged PyInstaller dist/ReOrder dir")
    args = parser.parse_args(argv)
    run_smoke_tests(
        args.installer.resolve(), args.checksums.resolve(), args.bundle_dir.resolve() if args.bundle_dir else None
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
