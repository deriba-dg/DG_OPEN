"""Simulated TUNE device: synthetic single-channel EEG in real time.

Useful for trying a protocol without hardware, for teaching, and for tests
(`speed` > 1 generates faster than real time). It listens to the experiment
context so the demo has something to show:

  * α (≈10 Hz) is stronger in rest phases and grows after the first
    conditions (post-phase gain 1.5, 1.25, 1.0 … for conditions 1, 2, 3 …)
  * a phase whose id contains "during" / "taste" adds chewing-like EMG
    bursts and weaker α (eyes open)
  * blinks every few seconds, 50 Hz mains hum, pink background
"""
from __future__ import annotations

import time

import numpy as np
from scipy.signal import lfilter, lfilter_zi

from .base import Device

FS = 500


class SimulatedDevice(Device):
    name = "デモ（疑似脳波）"
    sample_rate = FS

    def __init__(self, speed: float = 1.0, seed: int | None = None, condition_ids: list[str] | None = None) -> None:
        super().__init__()
        self.speed = speed
        self.rng = np.random.default_rng(seed)
        self.condition_ids = list(condition_ids or [])
        self._n = 0
        self._t0 = 0.0
        self._running = False
        # pink-ish background: two leaky integrators
        self._b1, self._a1 = [0.05], [1, -0.995]
        self._b2, self._a2 = [0.2], [1, -0.9]
        self._z1 = lfilter_zi(self._b1, self._a1) * 0
        self._z2 = lfilter_zi(self._b2, self._a2) * 0
        self._ph_a = self._ph_t = self._ph_b = 0.0
        self._alpha_gain = 1.0
        self._alpha_target = 1.0
        self._emg = 0.0
        self._next_blink = int(3 * FS)
        self._blinks: list[tuple[int, float]] = []
        self._phase = None
        self._condition = None

    def start(self) -> None:
        self._t0 = time.monotonic()
        self._n = 0
        self._running = True
        self.connected = True
        self.status = "デモ信号を生成中"

    def stop(self) -> None:
        self._running = False
        self.connected = False
        self.status = "停止"

    def set_context(self, phase: str | None, condition: str | None) -> None:
        self._phase, self._condition = phase, condition
        p = (phase or "").lower()
        eyes_open_task = "during" in p or "taste" in p or "試食" in p
        if eyes_open_task:
            self._alpha_target, self._emg = 0.6, 1.0
            return
        self._emg = 0.0
        if "post" in p and condition in self.condition_ids:
            k = self.condition_ids.index(condition)
            self._alpha_target = max(0.8, 1.5 - 0.25 * k)
        else:
            self._alpha_target = 1.0

    def read(self) -> np.ndarray:
        if self._running:
            due = int((time.monotonic() - self._t0) * FS * self.speed)
            if due > self._n:
                self._push(self.generate(due - self._n))
        return super().read()

    def generate(self, n: int) -> np.ndarray:
        """Next n samples (also used directly by tests and `tune_experiment simulate`)."""
        rng = self.rng
        t = (self._n + np.arange(n)) / FS
        w = rng.standard_normal(n)
        bg1, self._z1 = lfilter(self._b1, self._a1, w, zi=self._z1)
        bg2, self._z2 = lfilter(self._b2, self._a2, w, zi=self._z2)
        x = 6 * bg1 + 3 * bg2 + 0.8 * w

        # α gain glides toward its target (τ ≈ 3 s), frequency wanders a little
        tau = 3 * FS
        g = self._alpha_gain + (self._alpha_target - self._alpha_gain) * (1 - np.exp(-np.arange(1, n + 1) / tau))
        self._alpha_gain = float(g[-1]) if n else self._alpha_gain
        f_a = 10 + 0.4 * np.sin(2 * np.pi * t / 37)
        ph_a = self._ph_a + np.cumsum(2 * np.pi * f_a / FS + 0.02 * rng.standard_normal(n))
        self._ph_a = float(ph_a[-1]) if n else self._ph_a
        env = 0.7 + 0.3 * np.sin(2 * np.pi * t / 4.3)
        x += 9 * g * env * np.sin(ph_a)

        ph_t = self._ph_t + np.cumsum(np.full(n, 2 * np.pi * 6 / FS))
        self._ph_t = float(ph_t[-1]) if n else self._ph_t
        x += 3 * np.sin(ph_t)
        ph_b = self._ph_b + np.cumsum(np.full(n, 2 * np.pi * 20 / FS))
        self._ph_b = float(ph_b[-1]) if n else self._ph_b
        x += 1.5 * np.sin(ph_b)

        if self._emg > 0:  # chewing: ~1.2 Hz bursts of broadband muscle activity + jaw sway
            burst = np.clip(np.sin(2 * np.pi * 1.2 * t), 0, None) ** 2
            x += self._emg * (12 * burst * rng.standard_normal(n) + 15 * np.sin(2 * np.pi * 1.2 * t + 1))

        # blinks (a blink may straddle two chunks)
        while self._next_blink < self._n + n:
            self._blinks.append((self._next_blink, rng.uniform(120, 220)))
            self._next_blink += int(rng.uniform(2.5, 8) * FS)
        width = int(0.35 * FS)
        idx = self._n + np.arange(n)
        for start, amp in list(self._blinks):
            rel = idx - start
            m = (rel >= 0) & (rel < width)
            x[m] += amp * np.sin(np.pi * rel[m] / width) ** 2
            if start + width <= self._n + n:
                self._blinks.remove((start, amp))
        x += 0.8 * np.sin(2 * np.pi * 50 * t)
        self._n += n
        return x
