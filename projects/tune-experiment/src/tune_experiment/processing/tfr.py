"""Signal conditioning and Morlet time–frequency power."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, decimate, filtfilt, iirnotch


def condition_signal(x: np.ndarray, fs: float, notch=(50.0, 60.0), highpass: float = 0.5) -> np.ndarray:
    """Zero-phase mains notches (Q = 30) and a 2nd-order high-pass."""
    y = np.asarray(x, dtype=np.float64) - np.mean(x)
    for f0 in notch or []:
        if 0 < f0 < fs / 2:
            b, a = iirnotch(f0, 30.0, fs)
            y = filtfilt(b, a, y)
    if highpass and highpass > 0:
        b, a = butter(2, highpass / (fs / 2), "high")
        y = filtfilt(b, a, y)
    return y


def downsample(x: np.ndarray, fs: float, target: float = 250.0) -> tuple[np.ndarray, float]:
    q = int(fs // target)
    if q <= 1:
        return x, fs
    return decimate(x, q, zero_phase=True), fs / q


def n_cycles_for(freqs: np.ndarray) -> np.ndarray:
    return np.maximum(3.0, freqs / 2.0)


def morlet_power(x: np.ndarray, fs: float, freqs: np.ndarray, n_cycles: np.ndarray | None = None) -> np.ndarray:
    """Power (amplitude², µV²) at each frequency and sample: shape (F, N).

    Complex Morlet wavelets applied in the frequency domain: the wavelet with
    temporal width σ_t = n_cycles / (2π f) has a Gaussian spectrum centred on f
    with σ_f = 1 / (2π σ_t). It is scaled so a sinusoid of amplitude A gives
    |output| = A, hence power = A². The signal is mirror-padded so edges ring less.
    """
    freqs = np.asarray(freqs, dtype=float)
    n_cycles = n_cycles_for(freqs) if n_cycles is None else np.asarray(n_cycles, dtype=float)
    n = len(x)
    pad = min(n - 1, int(2 * fs))
    xp = np.concatenate([x[pad:0:-1], x, x[-2:-pad - 2:-1]]) if pad > 0 else x
    nfft = 1 << int(np.ceil(np.log2(len(xp))))
    X = np.fft.fft(xp, nfft)
    nu = np.fft.fftfreq(nfft, 1 / fs)
    sig_t = n_cycles / (2 * np.pi * freqs)
    out = np.empty((len(freqs), n))
    for i, (f, st) in enumerate(zip(freqs, sig_t)):
        H = 2.0 * np.exp(-2 * (np.pi * st) ** 2 * (nu - f) ** 2)
        H[nu < 0] = 0.0
        y = np.fft.ifft(X * H)[pad:pad + n]
        out[i] = (y.real ** 2 + y.imag ** 2)
    return out


def bin_mean(p: np.ndarray, fs: float, bin_s: float) -> np.ndarray:
    """Average (F, N) power into time bins of bin_s seconds → (F, N // step)."""
    step = max(1, int(round(bin_s * fs)))
    nb = p.shape[1] // step
    return p[:, : nb * step].reshape(p.shape[0], nb, step).mean(axis=2)
