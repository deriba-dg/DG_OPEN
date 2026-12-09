"""Common device interface.

A device streams µV samples at `sample_rate`. The GUI (or a script) calls
`read()` every few tens of milliseconds and gets everything that arrived
since the previous call, so recording never depends on GUI timing.
"""
from __future__ import annotations

import threading
from collections import deque

import numpy as np


class Device:
    name = "device"
    sample_rate = 500

    def __init__(self) -> None:
        self._buf: deque[np.ndarray] = deque()
        self._lock = threading.Lock()
        self.status = "未接続"
        self.connected = False
        self.error: str | None = None

    # -- to implement -------------------------------------------------------
    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    # -- optional -----------------------------------------------------------
    def set_context(self, phase: str | None, condition: str | None) -> None:
        """Told what the experiment is doing (the simulated device uses it)."""

    # -- shared -------------------------------------------------------------
    def _push(self, samples: np.ndarray) -> None:
        with self._lock:
            self._buf.append(np.asarray(samples, dtype=np.float64))

    def read(self) -> np.ndarray:
        with self._lock:
            if not self._buf:
                return np.empty(0)
            out = np.concatenate(list(self._buf))
            self._buf.clear()
        return out
