"""記録（または疑似脳波）から瞬きを除去し、前後の波形とスペクトルを図にする。

    python examples/02_remove_blinks.py --demo
    python examples/02_remove_blinks.py path/to/eeg.csv      # time,voltage の CSV（µV, 500 Hz）

blink_artifact() は「取り除く成分」を返します。クリーンな信号 = 元の信号 − その成分。
"""
import argparse

import matplotlib
import numpy as np
from scipy.signal import welch

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from tune_experiment.device import SimulatedDevice  # noqa: E402
from tune_experiment.processing.blink import MODELS, blink_artifact, detect_blinks  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("csv", nargs="?")
ap.add_argument("--demo", action="store_true")
ap.add_argument("--model", default="blink_direct", choices=list(MODELS))
ap.add_argument("--out", default="blink_removal.png")
args = ap.parse_args()

fs = 500
if args.csv:
    x = np.loadtxt(args.csv, delimiter=",", skiprows=1, usecols=1)
else:
    x = SimulatedDevice(seed=0).generate(30 * fs)  # 30 秒ぶんの疑似脳波

removed = blink_artifact(x, fs, args.model)
clean = x - removed
blinks = detect_blinks(removed, fs)  # 瞬きの時刻（秒）
print(f"{len(x) / fs:.0f} 秒・瞬き {len(blinks)} 回（{len(blinks) / (len(x) / fs) * 60:.1f} 回/分）")

t = np.arange(len(x)) / fs
fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.6), gridspec_kw={"width_ratios": [2, 1]})
a1.plot(t, x - np.median(x), lw=0.8, label="raw")
a1.plot(t, clean - np.median(clean), lw=0.8, label="cleaned")
a1.set_xlim(0, min(15, t[-1]))
a1.set_xlabel("time (s)")
a1.set_ylabel("µV")
a1.legend()
for sig, label in ((x, "raw"), (clean, "cleaned")):
    f, p = welch(sig, fs, nperseg=2 * fs)
    a2.semilogy(f[(f >= 1) & (f <= 40)], p[(f >= 1) & (f <= 40)], label=label)
a2.set_xlabel("Hz")
a2.set_ylabel("PSD (µV²/Hz)")
a2.legend()
fig.tight_layout()
fig.savefig(args.out, dpi=130)
print("saved", args.out)
