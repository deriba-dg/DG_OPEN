"""TUNE device over Bluetooth LE (bleak; Windows / macOS / Linux).

bleak is asyncio-based, so the connection lives on its own thread with its own
event loop; samples are handed to the GUI thread through Device._push/read.
"""
from __future__ import annotations

import asyncio
import threading

import numpy as np

from .base import Device
from .packet import DEFAULT_FULL_SCALE_MV, NUS_NOTIFY, NUS_SERVICE, SAMPLE_RATE, parse, to_microvolts


def scan(timeout: float = 5.0) -> list[tuple[str, str]]:
    """Return [(name, address)] of nearby TUNE devices (NUS service or XIAO name)."""
    from bleak import BleakScanner

    async def _scan():
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        out = []
        for dev, adv in found.values():
            name = dev.name or adv.local_name or ""
            uuids = [u.lower() for u in (adv.service_uuids or [])]
            if NUS_SERVICE in uuids or name.startswith("XIAO"):
                out.append((name or dev.address, dev.address))
        return sorted(out)

    return asyncio.run(_scan())


class BleDevice(Device):
    sample_rate = SAMPLE_RATE

    def __init__(self, address: str, name: str | None = None, reconnect_attempts: int = 5) -> None:
        super().__init__()
        self.address = address
        self.name = name or address
        self.reconnect_attempts = reconnect_attempts
        self.full_scale_mv = DEFAULT_FULL_SCALE_MV
        self._last_seq: int | None = None
        self._last_value = 0.0
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self.dropped_samples = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="tune_experiment-ble", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread:
            self._thread.join(timeout=5)
        self.connected = False
        self.status = "切断しました"

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._main())

    async def _main(self) -> None:
        from bleak import BleakClient

        self._stop = asyncio.Event()
        attempt = 0
        while not self._stop.is_set():
            lost = asyncio.Event()
            try:
                self.status = f"{self.name} に接続中…"
                async with BleakClient(self.address, disconnected_callback=lambda _c: lost.set()) as client:
                    self._last_seq = None
                    await client.start_notify(NUS_NOTIFY, self._on_notify)
                    self.connected, self.error, attempt = True, None, 0
                    self.status = f"{self.name} 接続中"
                    stop_task = asyncio.create_task(self._stop.wait())
                    lost_task = asyncio.create_task(lost.wait())
                    await asyncio.wait({stop_task, lost_task}, return_when=asyncio.FIRST_COMPLETED)
                    for t in (stop_task, lost_task):
                        t.cancel()
            except Exception as e:  # noqa: BLE001 - report any connection failure
                self.error = str(e)
            self.connected = False
            if self._stop.is_set():
                break
            attempt += 1
            if attempt > self.reconnect_attempts:
                self.status = f"接続できません: {self.error or '切断'}"
                break
            self.status = f"切断されました — 再接続 {attempt}/{self.reconnect_attempts}"
            await asyncio.sleep(min(5, attempt))

    def _on_notify(self, _char, data: bytearray) -> None:
        pkt = parse(bytes(data))
        if pkt is None:
            return
        if pkt.is_config:
            if pkt.config_full_scale_mv:
                self.full_scale_mv = pkt.config_full_scale_mv
            return
        # bridge small sequence gaps with the last value so sample time stays true
        gap = 0
        if self._last_seq is not None:
            gap = (pkt.seq - self._last_seq) & 0xFFFFFFFF
            if gap > SAMPLE_RATE:  # reset / wrap: don't invent seconds of data
                gap = 0
        self._last_seq = (pkt.seq + len(pkt.samples)) & 0xFFFFFFFF
        self.dropped_samples += gap
        uv = np.array([to_microvolts(a, self.full_scale_mv) for a in pkt.samples])
        if gap:
            uv = np.concatenate([np.full(gap, self._last_value), uv])
        if len(uv):
            self._last_value = float(uv[-1])
            self._push(uv)
