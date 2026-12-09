"""Artifact removal with pre-trained networks (numpy only, no PyTorch).

NOTE: the models are a prototype under development. The bundled weights are an
older version; a revised version is in preparation and will replace them
(see models/artifact-removal/ at the top of the repository). Treat the cleaned signal accordingly
and compare it with the uncleaned one (the app shows both).

The networks were trained on EEGdenoiseNet (Zhang et al. 2021). All share one
architecture — a compact 1-D U-Net (24 channels, kernel 9, pooling 4) on 2-s
windows at 256 Hz, each window demeaned and divided by its own σ — and differ
in what they were trained to remove and what they output:

    blink_direct      blinks (EOG)           outputs the cleaned window
    blink_residual    blinks (EOG)           outputs the artifact; cleaned = input − output
    eogemg_direct     blinks + muscle (EMG)  outputs the cleaned window
    eogemg_residual   blinks + muscle (EMG)  outputs the artifact

Either way this module works with the *removed component* (input − cleaned):
it is what gets subtracted, and blinks are counted from it. The muscle models
are validated on synthetic mixtures only.
tools/export_models.py converts PyTorch checkpoints to resources/models/*.npz.

Offline use follows blink_cleaner.py: resample to 256 Hz, reflect-pad, 2-s
windows with 50 % overlap, Hann overlap-add, resample back.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

MODEL_FS = 256
WIN = 512
BLINK_FLOOR_UV = 60.0  # TUNE-zone's physiological floor for a blink


def _conv(x: np.ndarray, w: np.ndarray, b: np.ndarray, relu: bool = True) -> np.ndarray:
    """'same' 1-D convolution. x: (B, Cin, L), w: (Cout, Cin, K)."""
    k = w.shape[2]
    pad = k // 2
    xp = np.pad(x, ((0, 0), (0, 0), (pad, pad)))
    win = sliding_window_view(xp, k, axis=2)  # (B, Cin, L, K)
    y = np.einsum("bilk,oik->bol", win, w, optimize=True) + b[None, :, None]
    return np.maximum(y, 0, out=y) if relu else y


def _pool(x: np.ndarray, f: int) -> np.ndarray:
    bsz, c, n = x.shape
    return x.reshape(bsz, c, n // f, f).max(axis=3)


def _upsample(x: np.ndarray, f: int) -> np.ndarray:
    """nn.Upsample(mode='linear', align_corners=False)."""
    n = x.shape[2]
    src = np.maximum((np.arange(n * f) + 0.5) / f - 0.5, 0)
    i0 = np.floor(src).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    a = (src - i0)[None, None, :]
    return x[:, :, i0] * (1 - a) + x[:, :, i1] * a


# name -> (label, what the network outputs)
MODELS = {
    "blink_direct": ("瞬き除去・直接推定", "clean"),
    "blink_residual": ("瞬き除去・引き算方式", "artifact"),
    "eogemg_direct": ("瞬き＋筋電除去・直接推定", "clean"),
    "eogemg_residual": ("瞬き＋筋電除去・引き算方式", "artifact"),
}
DEFAULT_MODEL = "blink_direct"


class BlinkModel:
    def __init__(self, name: str = DEFAULT_MODEL, weights: str | Path | None = None) -> None:
        if name not in MODELS:
            raise ValueError(f"unknown model '{name}' (choose from {', '.join(MODELS)})")
        self.name = name
        self.label, self.target = MODELS[name]
        path = Path(weights) if weights else Path(__file__).resolve().parent.parent / "resources" / "models" / f"{name}.npz"
        z = np.load(path)
        self.w = {k: z[k].astype(np.float32) for k in z.files}

    def removed(self, x: np.ndarray) -> np.ndarray:
        """Removed component of σ-normalised windows x (B, 512): input − cleaned."""
        y = self.forward(x)
        return y if self.target == "artifact" else np.asarray(x, dtype=np.float32) - y

    def forward(self, x: np.ndarray) -> np.ndarray:
        """x: (B, 512) σ-normalised windows → the network's raw output (B, 512)."""
        w = self.w
        c = lambda t, name, relu=True: _conv(t, w[name + ".weight"], w[name + ".bias"], relu)  # noqa: E731
        h = np.asarray(x, dtype=np.float32)[:, None, :]
        e1 = c(c(h, "e1.0"), "e1.2")
        e2 = c(c(_pool(e1, 4), "e2.0"), "e2.2")
        b = c(c(_pool(e2, 4), "b.0"), "b.2")
        d2 = c(c(np.concatenate([_upsample(b, 4), e2], axis=1), "d2.0"), "d2.2")
        d1 = c(c(np.concatenate([_upsample(d2, 4), e1], axis=1), "d1.0"), "d1.2")
        return c(d1, "out", relu=False)[:, 0, :]


@lru_cache(maxsize=None)
def get_model(name: str = DEFAULT_MODEL) -> BlinkModel:
    return BlinkModel(name)


def _as_model(model) -> BlinkModel:
    return model if isinstance(model, BlinkModel) else get_model(model or DEFAULT_MODEL)


def _resample(x: np.ndarray, m: int) -> np.ndarray:
    n = len(x)
    if m == n:
        return x.copy()
    return np.interp(np.linspace(0, n - 1, m), np.arange(n), x)


def blink_artifact(x: np.ndarray, fs: float, model: BlinkModel | str | None = None, batch: int = 64) -> np.ndarray:
    """Removed component (µV, same length/rate as x) for a model or model name. cleaned = x − it."""
    model = _as_model(model)
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if n < 8:
        return np.zeros(n)
    m = int(round(n * MODEL_FS / fs))
    s = _resample(x - x.mean(), m)
    pad = WIN
    idx = np.arange(-pad, m + pad)
    idx = np.abs(idx)
    idx = np.where(idx >= m, 2 * m - 2 - idx, idx).clip(0, m - 1)
    sp = s[idx]
    np_ = len(sp)
    starts = list(range(0, np_ - WIN + 1, WIN // 2))
    if starts[-1] != np_ - WIN:
        starts.append(np_ - WIN)
    hann = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(WIN) / (WIN - 1))
    acc = np.zeros(np_)
    cov = np.zeros(np_)
    for b0 in range(0, len(starts), batch):
        st = starts[b0:b0 + batch]
        win = np.stack([sp[a:a + WIN] for a in st])
        mu = win.mean(axis=1, keepdims=True)
        sd = win.std(axis=1, keepdims=True) + 1e-9
        pred = model.removed((win - mu) / sd) * sd
        for a, p in zip(st, pred):
            acc[a:a + WIN] += p * hann
            cov[a:a + WIN] += hann
    art = np.where(cov[pad:pad + m] > 1e-9, acc[pad:pad + m] / np.maximum(cov[pad:pad + m], 1e-9), 0)
    return _resample(art, n)


def detect_blinks(artifact: np.ndarray, fs: float) -> np.ndarray:
    """Blink times (s) from the removed artifact, TUNE-zone rule:
    peak ≥ max(60 µV, median + 6·1.4826·MAD), local maximum, 0.25 s refractory."""
    a = np.asarray(artifact)
    if len(a) < fs:
        return np.empty(0)
    med = np.median(a)
    dev = np.abs(a - med)
    thr = max(BLINK_FLOOR_UV, abs(med) + 6 * 1.4826 * np.median(dev))
    refr = int(0.25 * fs)
    out, last = [], -10 * refr
    cand = np.where((dev[1:-1] >= thr) & (dev[1:-1] >= dev[:-2]) & (dev[1:-1] >= dev[2:]))[0] + 1
    for i in cand:
        if i - last >= refr:
            out.append(i / fs)
            last = i
    return np.array(out)


class OnlineBlinkCleaner:
    """Blink removal on a live stream (used for the signal check before a session).

    Every `hop_s` the last 2 s are run through the network. Two outputs:

    * provisional — the hop *before* the newest one, from this single window
      (hop_s … 2·hop_s behind the input). Quick, but near the window's edge,
      where the network is least accurate.
    * refined — the hop `refine_s` further back. By then that stretch has been
      seen by several overlapping windows, away from their edges; their
      estimates are averaged with Hann weights, as in the offline method (but
      with 87.5 % overlap instead of 50 %). This is what offline analysis gives.

    A display can draw the provisional samples at once and replace them with the
    refined ones a moment later. Nothing is emitted during the first 2 s.
    """

    def __init__(self, fs: float, model: BlinkModel | str | None = None, hop_s: float = 0.25,
                 refine_s: float = 1.0) -> None:
        self.model = _as_model(model)
        self.win = int(round(2 * fs))
        self.hop = int(round(hop_s * fs))
        self.refine_hops = max(1, int(round(refine_s / hop_s)))
        self.buf = np.zeros(self.win)
        self.acc = np.zeros(self.win)  # Σ artifact·hann over the windows that covered each sample
        self.cov = np.zeros(self.win)  # Σ hann
        self.hann = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.win) / (self.win - 1))
        self.filled = 0
        self.since = 0
        self.last: float | None = None

    @property
    def provisional_delay(self) -> int:
        """Input index of the first provisional sample (= samples of delay, at most)."""
        return self.win - 2 * self.hop

    @property
    def refined_delay(self) -> int:
        return self.win - (2 + self.refine_hops) * self.hop

    def push(self, x: np.ndarray) -> np.ndarray:
        """Feed raw µV samples; returns the provisional cleaned samples that became available."""
        return self.push_both(x)[0]

    def push_both(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Feed raw µV samples; returns (provisional, refined) cleaned samples."""
        prov, fine, i, n = [], [], 0, len(x)
        while i < n:
            take = min(self.hop - self.since, n - i)
            for arr, new in ((self.buf, x[i:i + take]), (self.acc, 0.0), (self.cov, 0.0)):
                arr[:-take] = arr[take:]
                arr[-take:] = new
            self.filled += take
            self.since += take
            i += take
            if self.since >= self.hop:
                self.since = 0
                if self.filled >= self.win:
                    a, b = self._step()
                    prov.append(a)
                    fine.append(b)
        cat = lambda parts: np.concatenate(parts) if parts else np.empty(0)  # noqa: E731
        return cat(prov), cat(fine)

    def _step(self) -> tuple[np.ndarray, np.ndarray]:
        w = self.buf
        s = _resample(w - w.mean(), WIN)
        sd = s.std() + 1e-9
        art = _resample(self.model.removed((s / sd)[None, :])[0] * sd, self.win)
        self.acc += art * self.hann
        self.cov += self.hann
        # provisional: this window only, bent to meet the previous chunk
        clean = w - art
        end = self.win - self.hop
        seg = clean[end - self.hop:end].copy()
        if self.last is not None:
            seg += (self.last - clean[end - self.hop - 1]) * (1 - np.arange(1, self.hop + 1) / self.hop)
        self.last = float(seg[-1])
        # refined: Hann-weighted mean of every window that has covered that stretch so far
        r1 = self.win - (1 + self.refine_hops) * self.hop
        sl = slice(r1 - self.hop, r1)
        fine = w[sl] - self.acc[sl] / np.maximum(self.cov[sl], 1e-9)
        return seg, fine
