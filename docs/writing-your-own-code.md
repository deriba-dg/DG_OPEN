# 自分でコードを書くために

このリポジトリのコードを参考に、TUNE デバイスを使うプログラムを自分で書くための手引きです。
動く最小の例は [`examples/`](../examples) にあります。まずはそれを動かして、書き換えてみるのが近道です。

| 例 | 内容 |
|---|---|
| [`01_read_stream.py`](../examples/01_read_stream.py) | デバイスから読み、α の割合を表示する（約 40 行） |
| [`02_remove_blinks.py`](../examples/02_remove_blinks.py) | 記録から瞬きを除去し、前後を図にする |
| [`03_live_plot.py`](../examples/03_live_plot.py) | 最小のリアルタイム表示（瞬き除去つき） |
| [`04_raw_bleak.py`](../examples/04_raw_bleak.py) | このリポジトリのコードを使わず、Bluetooth から直接読む |

例 1〜3 は `--demo` を付けると、デバイスなし（疑似脳波）で動きます。

```bash
pip install -e projects/tune-experiment      # 部品として tune_experiment を使う
python examples/01_read_stream.py --demo
```

## 1. デバイスの仕様

- 前頭部・単チャネル、**500 Hz**、12 bit
- Bluetooth Low Energy（Nordic UART Service）。機器名は `XIAO…` で始まります
  - サービス `6E400001-B5A3-F393-E0A9-E50E24DCCA9E`
  - Notify 特性 `6E400003-B5A3-F393-E0A9-E50E24DCCA9E`
- パケット（リトルエンディアン）: `uint32 通し番号` `uint16 サンプル数` `uint16 × サンプル数`（ADC 値）
- 接続直後に設定パケットが 1 回届きます（通し番号が `0xFFFFFFFF`、続く `uint16` がフルスケール mV）
- **µV = (ADC − 2048) × フルスケール mV ÷ 4096**（フルスケールの既定は 3600）
- 通し番号が飛んでいたら、その数だけサンプルが欠落しています

これだけで読めます。`04_raw_bleak.py` がその実装で、ほかの言語（JavaScript の Web Bluetooth、Swift、Kotlin など）に移すときの見本になります。

## 2. tune_experiment を部品として使う

`projects/tune-experiment` は、アプリであると同時に、次の部品を取り出して使えるライブラリです。
画面（`gui/`）以外は Qt に依存しません。

### デバイス

```python
from tune_experiment.device import BleDevice, SimulatedDevice, scan

dev = SimulatedDevice()                      # または BleDevice(address) — scan() が [(名前, アドレス)] を返す
dev.start()
x = dev.read()                               # 前回の read() 以降に届いた µV（numpy 配列）。数十 ms ごとに呼ぶ
dev.stop()
```

`read()` は待たずにすぐ返るので、画面のタイマーやゲームのループからそのまま呼べます。
通信は別スレッドで動き、切断時は自動で再接続を試みます（`dev.status`、`dev.connected`）。

### 瞬き（と筋電）の除去

```python
from tune_experiment.processing.blink import blink_artifact, detect_blinks, OnlineBlinkCleaner

removed = blink_artifact(x, fs=500, model="blink_direct")   # 記録全体に（オフライン）
clean = x - removed
blink_times = detect_blinks(removed, fs=500)                # 瞬きの時刻（秒）

cleaner = OnlineBlinkCleaner(fs=500)                        # 流れてくるデータに（リアルタイム）
clean_chunk = cleaner.push(dev.read())                      # 約 0.3〜0.5 秒遅れで出てくる
```

モデルは `blink_direct` / `blink_residual` / `eogemg_direct` / `eogemg_residual` の 4 種です。
**モデルは開発中のプロトタイプです**（同梱の重みは旧バージョンで、修正版を準備中）。除去後の信号は、除去前と見比べて使ってください。
モデルの説明と限界は [`models/artifact-removal`](../models/artifact-removal) にあります。
とくに δ・θ 帯（ゆっくりした成分）は除去の影響を受けます。

### 周波数解析

```python
from tune_experiment.processing.tfr import condition_signal, morlet_power
import numpy as np

y = condition_signal(clean, fs=500)                         # 50/60 Hz ノッチ + 0.5 Hz ハイパス
power = morlet_power(y, 500, np.arange(1, 41))              # 形は (周波数, 時刻)、単位 µV²
```

短い区間のスペクトルなら `scipy.signal.welch` で十分です（`01_read_stream.py`）。

### 記録の読み書き

アプリの記録は、ふつうの CSV と JSON です。ほかの言語からもそのまま読めます。

```
<参加者>_<日時>/
  eeg.csv         time,voltage（開始からの秒, µV）
  events.csv      sample,time,trial,condition,phase,event,detail
  trials.csv      試行ごと: 条件、各フェーズの開始・終了サンプル、評価
  protocol.yaml   実行したプロトコル
  session.json    参加者、デバイス、乱数シード、試行順
```

```python
from tune_experiment.io import load_session
s = load_session("data/P001_20261201-101500")
s.eeg, s.fs, s.trials            # numpy 配列、500、試行の一覧
raw = s.to_mne()                 # MNE-Python で続きを解析する場合
```

### 実験の進行

`tune_experiment.session.SessionEngine` は、画面から独立した「実験の進行役」です。
サンプル数で時間を数えるので、フェーズの長さは記録上で正確になります。
自分の課題（認知タスクなど）を作るときは、`simulate.py`（約 30 行）が使い方の見本です。

## 3. 作るときに気をつけること

- **電源ノイズ**: 50 / 60 Hz が乗ります。表示・解析の前にノッチかローパスを。
- **瞬き・筋電**: 前頭部は瞬きの影響が大きい部位です。数十〜数百 µV の振れは、まず瞬きを疑ってください。
  噛む・話す・顔に力を入れると、20 Hz 以上に筋電が広く乗ります。
- **表示用のフィルタと解析用のフィルタを分ける**: リアルタイム表示には遅れのある因果的フィルタ（`sosfilt`）、
  記録の解析には位相のずれないフィルタ（`filtfilt`）を使います。
- **時間の基準はサンプル数**: Bluetooth はまとめて届くので、パソコンの時計ではなく、受け取ったサンプル数で時間を数えます。
  画面や音の提示は、データに対して数十〜百数十 ms ずれます。
- **単チャネル**: 部位の比較はできません。結果は「前頭部で測った信号」として読みます。
- **人を対象にする計測**: 所属機関の倫理審査と、参加者の同意・データ管理のルールに従ってください。医療機器ではありません。

## 4. このリポジトリに新しいプロジェクトを足す

`projects/` の下に、1 プロジェクト 1 フォルダで置きます。詳しくは [`CONTRIBUTING.md`](../CONTRIBUTING.md)。

```
projects/
  tune-experiment/     実験の実行と解析（デバイス接続・瞬き除去などの部品もここ）
  <あなたのプロジェクト>/
    README.md          何をするものか、動かし方
    pyproject.toml     （Python の場合）依存に tune-experiment を書けば、上の部品が使えます
    src/ …
```
