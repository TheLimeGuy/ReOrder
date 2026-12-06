from __future__ import annotations

import asyncio
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEVICE_COOKIE_NAME = "reorder_device_id"
DEFAULT_STATE_PATH = Path(__file__).resolve().parent / "device_state.json"
_DEVICE_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class DeviceSessionStore:
    """
    Tracks per-device last-viewed item positions keyed by a persistent cookie
    UUID (never by IP address), plus a global datasetEpoch and optional shared
    uploaded stock file so any dataset change resets all connected devices.
    """

    def __init__(self, state_path: Path = DEFAULT_STATE_PATH) -> None:
        self.state_path = state_path
        self._lock = threading.RLock()
        self.dataset_epoch: int = 1
        self.last_reset_reason: str | None = None
        self.devices: dict[str, dict[str, Any]] = {}
        self.active_stock_bytes: bytes | None = None
        self.active_stock_filename: str | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._load()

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
        devices = raw.get("devices")
        if isinstance(devices, dict):
            cleaned: dict[str, dict[str, Any]] = {}
            for dev_id, entry in devices.items():
                if (
                    isinstance(dev_id, str)
                    and _DEVICE_ID_RE.match(dev_id)
                    and isinstance(entry, dict)
                    and entry.get("epoch") == self.dataset_epoch
                ):
                    cleaned[dev_id] = entry
            self.devices = cleaned

    def _persist(self) -> None:
        payload = {
            "datasetEpoch": self.dataset_epoch,
            "lastResetReason": self.last_reset_reason,
            "devices": self.devices,
        }
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(
                json.dumps(payload, indent=2) + "\n", encoding="utf-8"
            )
        except OSError:
            pass

    def ensure_device_id(self, cookie_val: str | None) -> tuple[str, bool]:
        if cookie_val and _DEVICE_ID_RE.match(cookie_val.strip()):
            return cookie_val.strip(), False
        return uuid.uuid4().hex, True

    def get_device_position(self, device_id: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self.devices.get(device_id)
            if not entry or entry.get("epoch") != self.dataset_epoch:
                return None
            return dict(entry)

    def set_device_position(
        self, device_id: str, entry_key: str, item_no: str, epoch: int
    ) -> bool:
        with self._lock:
            if epoch != self.dataset_epoch:
                return False
            self.devices[device_id] = {
                "entryKey": entry_key,
                "itemNo": item_no,
                "epoch": epoch,
                "updatedAt": datetime.now(timezone.utc).isoformat(),
            }
            self._persist()
            return True

    def set_active_stock(self, raw: bytes, filename: str) -> None:
        with self._lock:
            self.active_stock_bytes = raw
            self.active_stock_filename = filename

    def clear_active_stock(self) -> None:
        with self._lock:
            self.active_stock_bytes = None
            self.active_stock_filename = None

    def bump_dataset_epoch(self, reason: str) -> int:
        with self._lock:
            self.dataset_epoch += 1
            self.last_reset_reason = reason
            self.devices.clear()
            self._persist()
            event = {
                "type": "dataset_reset",
                "epoch": self.dataset_epoch,
                "reason": reason,
            }
            subscribers = list(self._subscribers)

        for queue in subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return self.dataset_epoch

    def broadcast(self, event: dict[str, Any]) -> None:
        """Broadcast a real-time event (e.g. cart_updated, orders_updated) to SSE clients."""
        with self._lock:
            subscribers = list(self._subscribers)
        for queue in subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
        with self._lock:
            self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(queue)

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
