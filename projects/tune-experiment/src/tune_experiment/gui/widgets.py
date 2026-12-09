"""Small reusable widgets: live signal view, rating input, sound cue."""
from __future__ import annotations

import tempfile
import time
import wave
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QRadioButton, QSlider, QVBoxLayout, QWidget)
from scipy.signal import butter, ellip, iirnotch, sosfilt, sosfilt_zi, tf2sos, welch

from . import theme

pg.setConfigOptions(antialias=True, background=theme.SURFACE, foreground=theme.MUTED)

GAP_S = 0.25  # blank band ahead of the write position in the sweep
SPEC_S = 10.0  # data behind the spectrum: 10 s → 0.1 Hz resolution
RAW_COLOR = "#c9772b"  # trace / spectrum without blink removal
CLEAN_COLOR = theme.ACCENT  # with blink removal


def display_filter(fs: float, highpass: float, lowpass: float | None) -> np.ndarray:
    """Filter for the traces: Butterworth high-pass, 50 / 60 Hz notches, and optionally
    a steep (8th-order elliptic) low-pass — at 45 Hz it is flat to 45 Hz and takes
    another 39 dB off 50 Hz and 60 dB off 60 Hz, for when the notches leave mains hum."""
    sos = [butter(2, highpass, "high", fs=fs, output="sos")]
    for f0 in (50.0, 60.0):
        b, a = iirnotch(f0, 30.0, fs)
        sos.append(tf2sos(b, a))
    if lowpass:
        sos.append(ellip(8, 0.2, 60, lowpass, "low", fs=fs, output="sos"))
    return np.vstack(sos)


class _Stream:
    """One displayed signal: the trace (display filter → sweep buffer) and the last
    10 s for the spectrum (fixed 0.5 Hz high-pass + notches, so the choice of
    display filter doesn't change the spectrum)."""

    def __init__(self, fs: int, n: int, sos: np.ndarray) -> None:
        self.fs, self.n = fs, n
        self.set_filter(sos)
        self.sos_spec = display_filter(fs, 0.5, None)
        self.zi_spec = None
        self.buf = np.full(n, np.nan)  # sweep buffer, index = screen position
        self.index = 0  # input-sample time of the next sample written (screen position = index mod n)
        self.m = int(SPEC_S * fs)
        self.recent = np.zeros(self.m)  # last 10 s as displayed (for the y range)
        self.spec = np.zeros(self.m)  # last 10 s for the spectrum
        self.count = 0
        self.psd: np.ndarray | None = None  # smoothed over time

    @property
    def pos(self) -> int:
        return int(self.index % self.n)

    def resize(self, n: int) -> None:
        """Another sweep length: the trace starts again, the spectrum data stay."""
        self.n = n
        self.buf = np.full(n, np.nan)

    def set_filter(self, sos: np.ndarray) -> None:
        self.sos, self.zi = sos, None

    def push(self, x: np.ndarray) -> None:
        if len(x) == 0:
            return
        if self.zi is None:
            self.zi = sosfilt_zi(self.sos) * x[0]  # start in steady state: no DC step transient
        if self.zi_spec is None:
            self.zi_spec = sosfilt_zi(self.sos_spec) * x[0]
        y, self.zi = sosfilt(self.sos, x, zi=self.zi)
        ys, self.zi_spec = sosfilt(self.sos_spec, x, zi=self.zi_spec)
        k = min(len(y), self.n)
        self.buf[(self.index + len(y) - k + np.arange(k)) % self.n] = y[-k:]
        self.index += len(y)
        j = min(len(y), self.m)
        for arr, src in ((self.recent, y), (self.spec, ys)):
            arr[:-j] = arr[j:]
            arr[-j:] = src[-j:]
        self.count += len(y)

    def sweep(self) -> np.ndarray:
        y = self.buf.copy()
        y[(self.pos + np.arange(int(GAP_S * self.fs))) % self.n] = np.nan  # erase just ahead of the write position
        return y

    def spectrum(self, seg_s: float, f_max: float = 40.0) -> tuple[np.ndarray, np.ndarray] | None:
        """Welch PSD of the last ≤ 10 s: Hann segments of seg_s seconds, 50 % overlap,
        averaged, each zero-padded to 10 s so the curve is drawn on a 0.1 Hz grid.

        The zero-padding only interpolates: what can be told apart is still set
        by the segment length (about 1/seg_s Hz); shorter segments = more
        averages = a steadier curve."""
        k = min(self.count, self.m)
        if k < self.fs:
            return None
        nper = min(k, int(round(seg_s * self.fs)))
        f, p = welch(self.spec[-k:], self.fs, window="hann", nperseg=nper, noverlap=nper // 2, nfft=self.m,
                     detrend="constant")
        sel = (f >= 1) & (f <= f_max)
        f, p = f[sel], p[sel]
        self.psd = p if self.psd is None or len(self.psd) != len(p) else self.psd + (p - self.psd) * 0.3
        return f, self.psd


SCALE_RECENT_S = 2.0  # after a large disturbance the y range follows only the last 2 s …
SCALE_RECOVER = 5.0  # … "large" = the sweep holds something this many times bigger than the last 2 s
NICE = (1.0, 1.5, 2.0, 3.0, 5.0, 7.5)
GLIDE_S = 0.4  # duration of the move to a smaller range


def nice_ceil(v: float) -> float:
    """Smallest value of the 1–1.5–2–3–5–7.5 × 10ⁿ ladder that is ≥ v (like V/div steps on a scope)."""
    if v <= 0:
        return NICE[0]
    e = np.floor(np.log10(v))
    for m in NICE:
        if m * 10 ** e >= v * (1 - 1e-9):
            return float(m * 10 ** e)
    return float(10 ** (e + 1))


class AutoScale:
    """Axis extent that behaves like an oscilloscope's auto-range (peak hold).

    The extent only takes values from a ladder of steps (`snap`), so the axis is
    still most of the time. It grows at once when the data need more room. It
    shrinks to the largest step that was needed during the last `hold` seconds —
    so a single quiet moment doesn't make it jump — and glides there within a
    fraction of a second. While it is on its way down (another shrink within
    2 s, e.g. a filter settling after a disturbance) it looks back only a
    quarter of a second.
    """

    def __init__(self, snap, hold: float = 1.0, minimum: float | None = None) -> None:
        self.snap, self.hold, self.minimum = snap, hold, minimum
        self.reset()

    def reset(self) -> None:
        self.goal: float | None = None
        self.shown: float | None = None
        self.history: list[tuple[float, float]] = []  # (time, step needed then)
        self.last_shrink = -1e9
        self.glide_from = 0.0

    def update(self, needed: float, now: float) -> float:
        cand = self.snap(needed if self.minimum is None else max(needed, self.minimum))
        self.history.append((now, cand))
        if self.goal is None or cand > self.goal:
            self.goal = self.shown = cand  # grow immediately: nothing may be cut off
        else:
            look_back = 0.25 if now - self.last_shrink < 2.0 else self.hold
            start = now - look_back
            if self.history[0][0] <= start:  # the look-back period is fully observed
                # each entry stays in force until the next one
                first = max(i for i, (t, _c) in enumerate(self.history) if t <= start)
                peak = max(c for _t, c in self.history[first:])
                if peak < self.goal:
                    self.glide_from, self.goal, self.last_shrink = self.shown, peak, now
                del self.history[:max(0, max(i for i, (t, _c) in enumerate(self.history) if t <= now - self.hold))]
        # when shrinking, glide to the new step in GLIDE_S, however far it is
        u = min(1.0, (now - self.last_shrink) / GLIDE_S)
        self.shown = self.goal + (self.glide_from - self.goal) * (1 - u) ** 2 if u < 1 else self.goal
        return self.shown


class _WaveStack(QWidget):
    """Two plots, one above the other, whose *plot areas* have the same height: the
    lower one is taller by exactly the height of its time axis."""

    def __init__(self, top: QWidget, bottom: QWidget | None, extra: int) -> None:
        super().__init__()
        self.top, self.bottom, self.extra = top, bottom, extra
        top.setParent(self)
        if bottom is not None:
            bottom.setParent(self)

    def resizeEvent(self, _ev) -> None:  # noqa: N802 - Qt API
        w, h, gap = self.width(), self.height(), 2
        if self.bottom is None:
            self.top.setGeometry(0, 0, w, h)
            return
        h1 = max(20, (h - gap - self.extra) // 2)
        self.top.setGeometry(0, 0, w, h1)
        self.bottom.setGeometry(0, h1 + gap, w, h - h1 - gap)


AXIS_H = 34  # height of a labelled bottom axis


class LiveView(QFrame):
    """Live signal check.

    Left: the filtered signal drawn like an oscilloscope — from the left edge to
    the right, then overwriting from the left again (a blank band and a cursor
    mark the write position). With compare=True there are two traces, one above
    the other: without blink removal, and with it (TUNE's network, running live:
    drawn 0.3–0.5 s behind from a quick estimate, and redrawn about 1 s later
    with the overlap-averaged estimate that offline analysis uses).
    Right: Welch spectrum of the last 10 s, one curve per trace in the same
    colours, selectable resolution, on a log or linear power axis.
    The y axes auto-range like an oscilloscope: fixed steps, growing at once,
    shrinking after the signal has stayed small for a second (see AutoScale).
    """

    def __init__(self, fs: int = 500, seconds: float = 8.0, compare: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self.fs = fs
        self.seconds = seconds
        self.n = int(seconds * fs)
        self.compare = compare
        sos = display_filter(fs, 0.5, 45.0)
        self.raw = _Stream(fs, self.n, sos)
        # with blink removal: drawn at once from a quick estimate (prov), then replaced about
        # a second later by the better, overlap-averaged one (clean) — see OnlineBlinkCleaner
        self.clean = _Stream(fs, self.n, sos) if compare else None
        self.prov = _Stream(fs, self.n, sos) if compare else None
        self.cleaner = None  # created on first data (loads the model)
        self.model_name = None  # None = the default model
        self.recent_raw = np.zeros(2 * fs)  # unfiltered, for the quality check
        self.count = 0
        self.wave_scale = AutoScale(nice_ceil, minimum=10.0)  # half-range of the traces, µV
        self.spec_top = AutoScale(lambda v: np.ceil(v * 2) / 2)  # log₁₀ PSD: half-decade steps
        self.spec_bottom = AutoScale(lambda v: np.ceil(v * 2) / 2)  # tracks −(lower edge)
        self.spec_lin = AutoScale(nice_ceil)  # linear PSD: top of the axis
        self.t = np.arange(self.n) / fs

        grid = QGridLayout(self)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)

        head_l = QHBoxLayout()
        t1 = QLabel("波形")
        t1.setProperty("role", "title")
        self.hp = QComboBox()
        for f in (0.5, 1.0, 2.0):
            self.hp.addItem(f"ハイパス {f:g} Hz", f)
        self.lp = QComboBox()
        self.lp.addItem("ローパス 45 Hz", 45.0)
        self.lp.addItem("ローパス 30 Hz", 30.0)
        self.lp.addItem("ローパスなし", None)
        for c in (self.hp, self.lp):
            c.setToolTip("波形の表示だけに掛かります（50/60 Hz ノッチは常時）。記録・解析・スペクトルには影響しません。")
            c.currentIndexChanged.connect(self._filter_changed)
        self.quality = QLabel("信号なし")
        self.quality.setProperty("role", "badge")
        head_l.addWidget(t1)
        head_l.addWidget(self.hp)
        head_l.addWidget(self.lp)
        head_l.addStretch()
        head_l.addWidget(self.quality)
        head_r = QHBoxLayout()
        t2 = QLabel("スペクトル（直近 10 秒・Welch・0.1 Hz 刻み）")
        t2.setProperty("role", "title")
        self.scale = QComboBox()
        self.scale.addItem("対数", "log")
        self.scale.addItem("線形", "linear")
        self.scale.currentIndexChanged.connect(self._scale_changed)
        self.res = QComboBox()  # Welch segment length; every segment is zero-padded to 10 s
        for seg in (1.0, 2.0, 4.0, 10.0):
            self.res.addItem(f"窓 {seg:g} 秒", seg)
        self.res.setCurrentIndex(1)
        self.res.setToolTip("Welch 法の 1 区間の長さ（Hann 窓・50 % 重なり）。曲線は常に 0.1 Hz 刻み（ゼロ埋め）で描きます。\n"
                            "窓が短いほど平均の回数が多く滑らかで、長いほど近い周波数を見分けられます。")
        self.res.currentIndexChanged.connect(self._scale_changed)
        head_r.addWidget(t2)
        head_r.addStretch()
        head_r.addWidget(self.res)
        head_r.addWidget(self.scale)
        grid.addLayout(head_l, 0, 0)
        grid.addLayout(head_r, 0, 1)

        # axis ranges
        def combo(items, current, slot):
            c = QComboBox()
            for text, data in items:
                c.addItem(text, data)
            c.setCurrentIndex(current)
            c.currentIndexChanged.connect(slot)
            return c

        def caption(text):
            lab = QLabel(text)
            lab.setProperty("role", "caption")
            return lab

        self.wave_x = combo([(f"{v:g} 秒", float(v)) for v in (4, 8, 15, 30)],
                            [4, 8, 15, 30].index(int(seconds)) if int(seconds) in (4, 8, 15, 30) else 1, self._sweep_changed)
        self.wave_y = combo([("自動（可変）", None)] + [(f"±{v} µV", float(v)) for v in (25, 50, 100, 200, 500, 1000, 5000)],
                            0, lambda _i: self.wave_scale.reset())
        self.spec_x = combo([(f"1–{v} Hz", float(v)) for v in (20, 30, 40, 50, 100)], 2, self._spec_x_changed)
        self.spec_y = QComboBox()
        self.spec_y.currentIndexChanged.connect(self._spec_y_changed)
        range_l, range_r = QHBoxLayout(), QHBoxLayout()
        for lay, parts in ((range_l, (("横軸", self.wave_x), ("縦軸", self.wave_y))),
                           (range_r, (("横軸", self.spec_x), ("縦軸", self.spec_y)))):
            for text, c in parts:
                lay.addWidget(caption(text))
                lay.addWidget(c)
            lay.addStretch()
        grid.addLayout(range_l, 1, 0)
        grid.addLayout(range_r, 1, 1)

        def wave_plot(color: str, label: str | None):
            pw = pg.PlotWidget()
            pw.setLabel("left", "µV")
            pw.showGrid(y=True, alpha=0.15)
            pw.setXRange(0, seconds, padding=0)
            pw.setMouseEnabled(x=False, y=False)
            pw.hideButtons()
            pw.disableAutoRange()
            pw.getAxis("left").setWidth(52)
            curve = pw.plot(pen=pg.mkPen(color, width=1.2), connect="finite")
            cursor = pg.InfiniteLine(0, angle=90, pen=pg.mkPen(theme.BORDER, width=1))
            pw.addItem(cursor)
            if label:
                tag = pg.TextItem(label, color=color, anchor=(0, 0))
                tag.setParentItem(pw.getPlotItem().getViewBox())
                tag.setPos(6, 2)
            return pw, curve, cursor

        self.wave, self.curve, self.cursor = wave_plot(RAW_COLOR if compare else theme.ACCENT,
                                                       "除去なし" if compare else None)
        self.wave2 = None
        if compare:
            self.wave.getAxis("bottom").setStyle(showValues=False)
            self.wave.getAxis("bottom").setHeight(0)
            self.wave2, self.curve2, self.cursor2 = wave_plot(CLEAN_COLOR, "除去あり")
            self.wave2.setLabel("bottom", "秒")
            self.wave2.getAxis("bottom").setHeight(AXIS_H)
            self.wave2.setXLink(self.wave)
        else:
            self.wave.setLabel("bottom", "秒")
            self.wave.getAxis("bottom").setHeight(AXIS_H)
        waves = _WaveStack(self.wave, self.wave2, AXIS_H)

        self.spec = pg.PlotWidget()
        self.spec.setLabel("bottom", "Hz")
        self.spec.setXRange(1, self.spec_x.currentData(), padding=0)
        self.spec.setMouseEnabled(x=False, y=False)
        self.spec.hideButtons()
        self.spec.disableAutoRange()
        self.spec.getAxis("left").setWidth(52)
        self.spec.getAxis("bottom").setHeight(AXIS_H)
        self.spec.addItem(pg.LinearRegionItem((8, 13), movable=False, brush=(31, 78, 121, 26), pen=pg.mkPen(None)))
        if compare:
            self.spec.addLegend(offset=(-6, 6), labelTextSize="8pt")
            self.spec_curve = self.spec.plot(pen=pg.mkPen(RAW_COLOR, width=1.4), name="除去なし")
            self.spec_curve2 = self.spec.plot(pen=pg.mkPen(CLEAN_COLOR, width=1.6), name="除去あり")
        else:
            self.spec_curve = self.spec.plot(pen=pg.mkPen(theme.INK, width=1.5))
        grid.addWidget(waves, 2, 0)
        grid.addWidget(self.spec, 2, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(2, 1)
        self._scale_changed()

    def _filter_changed(self) -> None:
        sos = display_filter(self.fs, self.hp.currentData(), self.lp.currentData())
        for st in (self.raw, self.clean, self.prov):
            if st is not None:
                st.set_filter(sos)

    def set_model(self, name: str) -> None:
        """Switch the artifact-removal network; the 'with removal' trace starts afresh."""
        if not self.compare or name == self.model_name:
            return
        self.model_name = name
        self.cleaner = None
        sos = self.raw.sos
        self.clean, self.prov = _Stream(self.fs, self.n, sos), _Stream(self.fs, self.n, sos)
        self.curve2.setData([], [])

    def _sweep_changed(self) -> None:
        """Another sweep length (x range of the traces)."""
        self.seconds = self.wave_x.currentData()
        self.n = int(self.seconds * self.fs)
        self.t = np.arange(self.n) / self.fs
        for st in (self.raw, self.clean, self.prov):
            if st is not None:
                st.resize(self.n)
        self.wave.setXRange(0, self.seconds, padding=0)

    def _spec_x_changed(self) -> None:
        self.spec.setXRange(1, self.spec_x.currentData(), padding=0)
        self._spec_y_changed()

    def _spec_y_changed(self) -> None:
        for sc in (self.spec_top, self.spec_bottom, self.spec_lin):
            sc.reset()
        self._draw_spectrum()

    def _fill_spec_y(self) -> None:
        """Fixed y ranges on offer depend on the power scale."""
        log = self.scale.currentData() == "log"
        self.spec_y.blockSignals(True)
        self.spec_y.clear()
        self.spec_y.addItem("自動（可変）", None)
        for lo, hi in (((-2, 2), (-3, 3), (-4, 4), (-3, 5), (-6, 6)) if log else
                       ((0, 1), (0, 5), (0, 20), (0, 50), (0, 200), (0, 1000))):
            self.spec_y.addItem(f"{lo}〜{hi}", (float(lo), float(hi)))
        self.spec_y.blockSignals(False)

    def _scale_changed(self) -> None:
        log = self.scale.currentData() == "log"
        if self.sender() is self.scale or self.spec_y.count() == 0:
            self._fill_spec_y()
        self.spec.setLabel("left", "log₁₀ PSD" if log else "PSD (µV²/Hz)")
        for sc in (self.spec_top, self.spec_bottom, self.spec_lin):
            sc.reset()  # jump to the new scale
        self._draw_spectrum()

    def push(self, x: np.ndarray) -> None:
        if len(x) == 0:
            return
        self.raw.push(x)
        if self.compare:
            if self.cleaner is None:
                from ..processing.blink import OnlineBlinkCleaner
                self.cleaner = OnlineBlinkCleaner(self.fs, self.model_name)
                # each output stream starts at the input time of its first sample
                start = self.raw.index - len(x)  # input time of the cleaner's first sample
                self.prov.index = start + self.cleaner.provisional_delay
                self.clean.index = start + self.cleaner.refined_delay
            quick, fine = self.cleaner.push_both(x)
            self.prov.push(quick)
            self.clean.push(fine)
        j = min(len(x), len(self.recent_raw))
        self.recent_raw = np.roll(self.recent_raw, -j)
        self.recent_raw[-j:] = x[-j:]
        self.count += len(x)

    def _draw_spectrum(self) -> None:
        log = self.scale.currentData() == "log"
        lo, hi = np.inf, -np.inf
        for stream, curve in ((self.raw, self.spec_curve), (self.clean, getattr(self, "spec_curve2", None))):
            got = stream.spectrum(self.res.currentData(), self.spec_x.currentData()) if stream is not None else None
            if got is None:
                continue
            f, p = got
            y = np.log10(p + 1e-12) if log else p
            curve.setData(f, y)
            lo, hi = min(lo, float(y.min())), max(hi, float(y.max()))
        if not np.isfinite(lo):
            return
        fixed = self.spec_y.currentData()
        now = time.monotonic()
        if fixed is not None:
            self.spec.setYRange(fixed[0], fixed[1], padding=0)
        elif log:
            self.spec.setYRange(-self.spec_bottom.update(-(lo - 0.1), now), self.spec_top.update(hi + 0.1, now), padding=0)
        else:
            self.spec.setYRange(0.0, self.spec_lin.update(hi * 1.05, now), padding=0)

    def _draw_wave(self, stream: _Stream, pw, curve, cursor, head: _Stream | None = None) -> None:
        if head is None:
            y, pos = stream.sweep(), stream.pos
        else:  # refined data up to its write position, the quick estimate from there to the head
            y, pos = stream.buf.copy(), head.pos
            ahead = (stream.pos + np.arange((head.pos - stream.pos) % self.n)) % self.n
            y[ahead] = head.buf[ahead]
            y[(pos + np.arange(int(GAP_S * self.fs))) % self.n] = np.nan
        curve.setData(self.t, y, connect="finite")
        cursor.setValue(pos / self.fs)

    def _extent(self) -> float:
        """How much room the traces need, in µV (99.8th percentile of |µV|: a glitch of
        a few samples doesn't count, a blink does).

        Normally taken over the whole sweep, so the scale stays put between
        blinks. After a large disturbance (the sweep still shows something
        ≥ 5× bigger than anything in the last 2 s) only the last 2 s count, so
        the scale comes back without waiting for the disturbance to be overwritten.
        """
        def reach(seconds: float) -> float:
            k = int(seconds * self.fs)
            return max((float(np.percentile(np.abs(st.recent[-min(st.count, k):]), 99.8))
                        for st in (self.raw, self.clean, self.prov) if st is not None and st.count), default=0.0)

        whole, recent = reach(min(self.seconds, SPEC_S)), reach(SCALE_RECENT_S)
        return recent if whole > SCALE_RECOVER * max(recent, 1.0) else whole

    def redraw(self) -> None:
        if self.count < 10:
            return
        self._draw_wave(self.raw, self.wave, self.curve, self.cursor)
        if self.compare and self.prov.count:
            self._draw_wave(self.clean, self.wave2, self.curve2, self.cursor2, head=self.prov)
        # one y range for both traces (in practice set by the trace without removal)
        half = self.wave_y.currentData() or self.wave_scale.update(1.1 * self._extent(), time.monotonic())
        for pw in (self.wave, getattr(self, "wave2", None)):
            if pw is not None:
                pw.setYRange(-half, half, padding=0)
        self._draw_spectrum()
        k = min(self.count, len(self.recent_raw))
        r = self.recent_raw[-k:]
        sd = float(np.std(self.raw.spec[-k:]))
        if np.ptp(r) < 0.5:
            self.quality.setText("信号が平坦（電極の接触を確認）")
            theme.set_state(self.quality, state="warn")
        elif np.max(np.abs(r - np.median(r))) > 1500:
            self.quality.setText(f"振幅が過大（体動・接触不良?）  SD {sd:.0f} µV")
            theme.set_state(self.quality, state="warn")
        else:
            self.quality.setText(f"信号 OK  ·  SD {sd:.1f} µV")
            theme.set_state(self.quality, state="ok")


class RatingWidget(QWidget):
    """All ratings of one trial; emits `submitted({id: value})`."""

    submitted = Signal(dict)

    def __init__(self, ratings, big: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.ratings = ratings
        self.inputs = {}
        lay = QVBoxLayout(self)
        size = "22px" if big else "13px"
        for r in ratings:
            q = QLabel(r.question)
            q.setStyleSheet(f"font-size: {size}; font-weight: 600;")
            lay.addWidget(q)
            row = QGridLayout()
            lo, hi = QLabel(r.min_label), QLabel(r.max_label)
            for l in (lo, hi):
                l.setStyleSheet(f"font-size: {size};")
            hi.setAlignment(Qt.AlignRight)
            if r.type == "vas":
                s = QSlider(Qt.Horizontal)
                s.setRange(0, 100)
                s.setValue(50)
                s.setMinimumWidth(640 if big else 240)
                row.addWidget(s, 0, 0, 1, 2)
                row.addWidget(lo, 1, 0)
                row.addWidget(hi, 1, 1)
                self.inputs[r.id] = lambda s=s: float(s.value())
            else:
                group = QButtonGroup(self)
                box = QHBoxLayout()
                for k in range(1, r.points + 1):
                    b = QRadioButton(str(k))
                    b.setStyleSheet(f"font-size: {size};")
                    group.addButton(b, k)
                    box.addWidget(b)
                row.addWidget(lo, 0, 0)
                row.addLayout(box, 0, 1)
                row.addWidget(hi, 0, 2)
                self.inputs[r.id] = lambda g=group: float(g.checkedId()) if g.checkedId() > 0 else None
            lay.addLayout(row)
            lay.addSpacing(10 if big else 4)
        self.button = QPushButton("評価を送信")
        self.button.setStyleSheet(f"font-size: {size}; padding: 6px 18px;")
        self.button.clicked.connect(self._submit)
        self.hint = QLabel("")
        self.hint.setStyleSheet(f"color: {theme.DANGER};")
        lay.addWidget(self.button, alignment=Qt.AlignLeft)
        lay.addWidget(self.hint)

    def _submit(self) -> None:
        vals = {k: f() for k, f in self.inputs.items()}
        missing = [r.question for r in self.ratings if vals[r.id] is None]
        if missing:
            self.hint.setText("未回答: " + "、".join(missing))
            return
        self.submitted.emit(vals)


class Cue:
    """Short soft tone for phase changes (QtMultimedia if present, else system beep)."""

    def __init__(self) -> None:
        self.effect = None
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QSoundEffect

            path = Path(tempfile.gettempdir()) / "tune_experiment_cue.wav"
            fs, dur = 44100, 0.6
            t = np.arange(int(fs * dur)) / fs
            y = 0.35 * np.sin(2 * np.pi * 660 * t) * np.exp(-t * 6) * np.minimum(1, t * 200)
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(fs)
                w.writeframes((y * 32767).astype("<i2").tobytes())
            self.effect = QSoundEffect()
            self.effect.setSource(QUrl.fromLocalFile(str(path)))
            self.effect.setVolume(0.8)
        except Exception:  # noqa: BLE001 - sound is optional
            self.effect = None

    def play(self) -> None:
        if self.effect is not None:
            self.effect.play()
        else:
            from PySide6.QtWidgets import QApplication
            QApplication.beep()
