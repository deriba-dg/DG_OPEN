"""最小のリアルタイム表示: 波形（瞬き除去つき）を 5 秒ぶん流す。自作アプリの出発点に。

    python examples/03_live_plot.py --demo
    python examples/03_live_plot.py                  # 最初に見つかった TUNE デバイス

仕組みは 3 つだけ:
  1. タイマーで 40 ms ごとに dev.read() を呼ぶ
  2. OnlineBlinkCleaner に通す（約 0.3〜0.5 秒遅れで、瞬きを除いた信号が出てくる）
  3. 直近 5 秒を描く
"""
import argparse
import sys

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from scipy.signal import butter, sosfilt, sosfilt_zi

from tune_experiment.device import SimulatedDevice
from tune_experiment.processing.blink import OnlineBlinkCleaner

ap = argparse.ArgumentParser()
ap.add_argument("--demo", action="store_true")
ap.add_argument("--seconds", type=float, default=0, help="この秒数で自動終了（0 = 閉じるまで）")
args = ap.parse_args()

if args.demo:
    dev = SimulatedDevice()
else:
    from tune_experiment.device import BleDevice, scan
    found = scan(5.0)
    if not found:
        raise SystemExit("TUNE デバイスが見つかりません")
    dev = BleDevice(found[0][1], found[0][0])

fs = dev.sample_rate
cleaner = OnlineBlinkCleaner(fs)                      # 既定のモデル（瞬き除去・直接推定）
sos = butter(2, [1, 40], "bandpass", fs=fs, output="sos")  # 表示用の 1–40 Hz
state = {"zi": None, "buf": np.zeros(5 * fs)}

app = QApplication(sys.argv)
win = pg.PlotWidget(title="TUNE — blink-removed EEG (1–40 Hz)")
win.setLabel("left", "µV")
win.setLabel("bottom", "s")
curve = win.plot(pen=pg.mkPen("#1f4e79", width=1.2))
win.resize(900, 320)
win.show()


def tick() -> None:
    clean = cleaner.push(dev.read())  # まだ出力がなければ空の配列
    if len(clean) == 0:
        return
    if state["zi"] is None:
        state["zi"] = sosfilt_zi(sos) * clean[0]
    y, state["zi"] = sosfilt(sos, clean, zi=state["zi"])
    state["buf"] = np.concatenate([state["buf"], y])[-5 * fs:]
    curve.setData(np.arange(len(state["buf"])) / fs, state["buf"])


dev.start()
timer = QTimer()
timer.timeout.connect(tick)
timer.start(40)
if args.seconds:
    QTimer.singleShot(int(args.seconds * 1000), app.quit)
app.exec()
dev.stop()
