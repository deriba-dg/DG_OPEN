"""TUNE デバイスから脳波を読み、1 秒ごとに α の割合を表示する。

    python examples/01_read_stream.py --demo         # デバイスなし（疑似脳波）
    python examples/01_read_stream.py                # 最初に見つかった TUNE デバイス

tune_experiment の Device は、start() したあと read() を呼ぶたびに
「前回から届いたぶんの µV サンプル（numpy 配列、500 Hz）」を返します。
"""
import argparse
import time

import numpy as np
from scipy.signal import welch

from tune_experiment.device import SimulatedDevice

ap = argparse.ArgumentParser()
ap.add_argument("--demo", action="store_true", help="疑似脳波を使う")
ap.add_argument("--seconds", type=float, default=20)
args = ap.parse_args()

if args.demo:
    dev = SimulatedDevice()
else:
    from tune_experiment.device import BleDevice, scan
    found = scan(5.0)  # [(名前, アドレス)]
    if not found:
        raise SystemExit("TUNE デバイスが見つかりません（電源と Bluetooth を確認）")
    dev = BleDevice(found[0][1], found[0][0])

fs = dev.sample_rate
dev.start()
buf = np.empty(0)
t0 = time.time()
try:
    while time.time() - t0 < args.seconds:
        time.sleep(0.1)
        buf = np.concatenate([buf, dev.read()])[-4 * fs:]  # 直近 4 秒を保持
        if len(buf) >= 2 * fs and int((time.time() - t0) * 10) % 10 == 0:
            f, p = welch(buf, fs, nperseg=2 * fs)
            alpha = p[(f >= 8) & (f <= 13)].sum()
            total = p[(f >= 4) & (f <= 40)].sum()
            print(f"{time.time() - t0:5.1f} s  α（8–13 Hz）が 4–40 Hz に占める割合 {alpha / total:5.2f}   {dev.status}")
finally:
    dev.stop()
