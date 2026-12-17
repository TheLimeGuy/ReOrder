from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEVICE_COOKIE_NAME = "reorder_device_id"
DEFAULT_STATE_PATH = Path(__file__).resolve().parents[1] / "data" / "device_state.json"
_DEVICE_ID_RE = re.compile(r"^[a-f0-9]{32}$")
MAX_SSE_SUBSCRIBERS = 64
MAX_TRACKED_DEVICES = 500
MAX_ENTRY_KEY_LENGTH = 256
MAX_ITEM_NO_LENGTH = 128


class TooManySubscribersError(RuntimeError):
    """Raised when the maximum number of concurrent SSE subscribers is reached."""


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write bytes to path using a temp file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            tmp_file.write(data)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class DeviceSessionStore:
    """
    Tracks per-device last-viewed item positions keyed by a persistent cookie
    UUID (never by IP address), plus a global datasetEpoch and optional shared
    uploaded stock file so any dataset change resets all connected devices.
    """

    def __init__(
        self,
        state_path: Path = DEFAULT_STATE_PATH,
        *,
        max_subscribers: int = MAX_SSE_SUBSCRIBERS,
        max_devices: int = MAX_TRACKED_DEVICES,
    ) -> None:
        self.state_path = state_path
        self._lock = threading.RLock()
        self.max_subscribers = max(1, max_subscribers)
        self.max_devices = max(1, max_devices)
        self.dataset_epoch: int = 1
        self.last_reset_reason: str | None = None
        self.devices: dict[str, dict[str, Any]] = {}
        self.active_stock_bytes: bytes | None = None
        self.active_stock_filename: str | None = None
        self._subscribers: dict[
            asyncio.Queue[dict[str, Any] | None], asyncio.AbstractEventLoop | None
        ] = {}
        self._load()

    @property
    def active_stock_path(self) -> Path:
        return self.state_path.parent / "active_stock.bin"

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    @staticmethod
    def _bound_device_entry(entry: dict[str, Any]) -> dict[str, Any]:
        bounded = dict(entry)
        if "entryKey" in bounded:
            bounded["entryKey"] = str(bounded.get("entryKey") or "")[:MAX_ENTRY_KEY_LENGTH]
        if "itemNo" in bounded:
            bounded["itemNo"] = str(bounded.get("itemNo") or "")[:MAX_ITEM_NO_LENGTH]
        return bounded

    def _evict_lru_devices(self) -> None:
        while len(self.devices) > self.max_devices:
            oldest_id = next(iter(self.devices))
            del self.devices[oldest_id]

    def _load(self) -> None:
        if not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        epoch = raw.get("datasetEpoch")
        if isinstance(epoch, int) and epoch >= 1:
            self.dataset_epoch = epoch
        reason = raw.get("lastResetReason")
        if isinstance(reason, str) or reason is None:
            self.last_reset_reason = reason
        stock_name = raw.get("activeStockName")
        if isinstance(stock_name, str) and stock_name.strip() and self.active_stock_path.exists():
            try:
                stock_bytes = self.active_stock_path.read_bytes()
            except OSError:
                stock_bytes = b""
            if stock_bytes:
                self.active_stock_bytes = stock_bytes
                self.active_stock_filename = stock_name.strip()
        devices = raw.get("devices")
        if isinstance(devices, dict):
            valid_entries: list[tuple[str, dict[str, Any]]] = []
            for dev_id, entry in devices.items():
                if (
                    isinstance(dev_id, str)
                    and _DEVICE_ID_RE.match(dev_id)
                    and isinstance(entry, dict)
                    and entry.get("epoch") == self.dataset_epoch
                ):
                    valid_entries.append((dev_id, self._bound_device_entry(entry)))
            if len(valid_entries) > self.max_devices:
                valid_entries.sort(key=lambda pair: str(pair[1].get("updatedAt") or ""))
                valid_entries = valid_entries[-self.max_devices :]
            self.devices = dict(valid_entries)

    def _persist(self) -> None:
        payload = {
            "datasetEpoch": self.dataset_epoch,
            "lastResetReason": self.last_reset_reason,
            "activeStockName": self.active_stock_filename,
            "devices": self.devices,
        }
        try:
            _atomic_write_bytes(
                self.state_path,
                (json.dumps(payload, indent=2) + "\n").encode("utf-8"),
            )
        except OSError:
            pass

    def ensure_device_id(self, cookie_val: str | None) -> tuple[str, bool]:
        if cookie_val and _DEVICE_ID_RE.match(cookie_val.strip()):
            return cookie_val.strip(), False
        return uuid.uuid4().hex, True

    def current_epoch(self) -> int:
        with self._lock:
            return self.dataset_epoch

    def stock_snapshot(self) -> tuple[bytes | None, int, str | None]:
        """Atomically read (active_stock_bytes, dataset_epoch, active_stock_filename)."""
        with self._lock:
            return self.active_stock_bytes, self.dataset_epoch, self.active_stock_filename

    def get_device_position(self, device_id: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self.devices.get(device_id)
            if not entry or entry.get("epoch") != self.dataset_epoch:
                return None
            # Refresh LRU ordering without triggering unnecessary disk writes
            self.devices[device_id] = self.devices.pop(device_id)
            return dict(entry)

    def set_device_position(
        self, device_id: str, entry_key: str, item_no: str, epoch: int
    ) -> bool:
        saved, _ = self.set_device_position_with_epoch(device_id, entry_key, item_no, epoch)
        return saved

    def set_device_position_with_epoch(
        self, device_id: str, entry_key: str, item_no: str, epoch: int
    ) -> tuple[bool, int]:
        with self._lock:
            if epoch != self.dataset_epoch:
                return False, self.dataset_epoch
            self.devices.pop(device_id, None)
            self.devices[device_id] = {
                "entryKey": str(entry_key or "")[:MAX_ENTRY_KEY_LENGTH],
                "itemNo": str(item_no or "")[:MAX_ITEM_NO_LENGTH],
                "epoch": epoch,
                "updatedAt": datetime.now(timezone.utc).isoformat(),
            }
            self._evict_lru_devices()
            self._persist()
            return True, self.dataset_epoch

    def set_active_stock(self, raw: bytes, filename: str) -> None:
        with self._lock:
            self.active_stock_bytes = raw
            self.active_stock_filename = filename
            try:
                _atomic_write_bytes(self.active_stock_path, raw)
            except OSError:
                pass
            self._persist()

    def clear_active_stock(self) -> None:
        with self._lock:
            self.active_stock_bytes = None
            self.active_stock_filename = None
            try:
                if self.active_stock_path.exists():
                    self.active_stock_path.unlink()
            except OSError:
                pass
            if self.state_path.exists():
                self._persist()

    @staticmethod
    def _enqueue_on_loop(
        queue: asyncio.Queue[dict[str, Any] | None],
        event: dict[str, Any] | None,
    ) -> None:
        is_priority = event is None or event.get("type") == "dataset_reset"
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            if not is_priority:
                return
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    def _dispatch_subscribers(self, event: dict[str, Any] | None) -> None:
        with self._lock:
            subscribers = list(self._subscribers.items())
        stale: list[asyncio.Queue[dict[str, Any] | None]] = []
        for queue, loop in subscribers:
            if loop is not None:
                try:
                    if loop.is_closed():
                        stale.append(queue)
                        continue
                    loop.call_soon_threadsafe(self._enqueue_on_loop, queue, event)
                except RuntimeError:
                    stale.append(queue)
            else:
                self._enqueue_on_loop(queue, event)
        if stale:
            with self._lock:
                for q in stale:
                    self._subscribers.pop(q, None)

    def bump_dataset_epoch(self, reason: str) -> int:
        with self._lock:
            self.dataset_epoch += 1
            self.last_reset_reason = reason
            self.devices.clear()
            self._persist()
            new_epoch = self.dataset_epoch
            event: dict[str, Any] = {
                "type": "dataset_reset",
                "epoch": new_epoch,
                "reason": reason,
            }

        self._dispatch_subscribers(event)
        return new_epoch

    def broadcast(self, event: dict[str, Any]) -> None:
        """Broadcast a real-time event (e.g. cart_updated, orders_updated) to SSE clients."""
        self._dispatch_subscribers(event)

    def close_all_subscribers(self) -> None:
        """Signal all active SSE subscriber streams to close promptly."""
        self._dispatch_subscribers(None)

    def subscribe(self) -> asyncio.Queue[dict[str, Any] | None]:
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=32)
        with self._lock:
            if len(self._subscribers) >= self.max_subscribers:
                raise TooManySubscribersError("Maximum concurrent SSE subscribers reached")
            self._subscribers[queue] = loop
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any] | None]) -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    def snapshot(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            return {
                "deviceId": device_id,
                "datasetEpoch": self.dataset_epoch,
                "lastResetReason": self.last_reset_reason,
                "activeStockName": self.active_stock_filename,
                "position": self.get_device_position(device_id),
            }


session_store = DeviceSessionStore()
