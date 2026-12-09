# アーチファクト除去モデル

前頭部・単チャネルの脳波から、瞬き（と筋電）によるアーチファクトを取り除く、**機械学習によるモデル**です。

> **現在開発中のプロトタイプです。** 同梱している重みは旧バージョンで、修正版を準備中です。
> 性能や挙動は今後変わります。除去後の信号は、除去前の信号と見比べて使ってください。

## これは何か

- 多チャネルの脳波計では、独立成分分析（ICA）などで瞬きの成分を分離できます。
  単チャネルではその方法が使えないので、波形そのものから「どこがアーチファクトか」を学習したモデルで取り除きます。
- モデルは小さな 1 次元の畳み込みネットワーク（U-Net、パラメータ約 26 万個）です。
  2 秒ぶんの波形（256 Hz に変換した 512 点）を入力し、同じ長さの波形を出力します。
- 入力は 2 秒の窓ごとに平均を引き、標準偏差で割ってからモデルに渡します。出力は同じ標準偏差で元の大きさに戻します。
  このため、信号の大きさ（機器や単位の違い）に左右されにくくなっています。
- PyTorch で学習し、重みだけを NumPy 形式に変換して同梱しています。使うときに PyTorch は不要です。

## 4 つのモデル

除去する対象と、出力の方式の組み合わせで 4 種類あります。構造は 4 つとも同じです。

| 名前 | 除去するもの | 出力の方式 |
|---|---|---|
| `blink_direct` | 瞬き | クリーンな信号を直接推定する |
| `blink_residual` | 瞬き | アーチファクト成分を推定し、入力から引く |
| `eogemg_direct` | 瞬き＋筋電 | クリーンな信号を直接推定する |
| `eogemg_residual` | 瞬き＋筋電 | アーチファクト成分を推定し、入力から引く |

## 置き場所

| もの | 場所 |
|---|---|
| 重み（`.npz`） | [`projects/tune-experiment/src/tune_experiment/resources/models/`](../../projects/tune-experiment/src/tune_experiment/resources/models) |
| モデルを動かすコード | [`projects/tune-experiment/src/tune_experiment/processing/blink.py`](../../projects/tune-experiment/src/tune_experiment/processing/blink.py) |
| PyTorch の重みから変換するスクリプト | [`projects/tune-experiment/tools/export_models.py`](../../projects/tune-experiment/tools/export_models.py) |
| 論文 | [`paper/`](paper)（準備中。公開後にここへ置きます） |

重みを TUNE-experiment のパッケージの中に置いているのは、アプリをインストールしたときに一緒に入るようにするためです。

## 使い方

TUNE-experiment のアプリでは、準備画面の「アーチファクト除去モデル」で選びます。除去あり・なしの波形と解析結果が並んで表示されます。

自分のコードから使う場合:

```python
from tune_experiment.processing.blink import blink_artifact, detect_blinks, OnlineBlinkCleaner

# 記録全体に（オフライン）。x は µV の numpy 配列、fs はサンプリング周波数
removed = blink_artifact(x, fs=500, model="blink_direct")   # 取り除く成分
clean = x - removed
blink_times = detect_blinks(removed, fs=500)                # 瞬きの時刻（秒）

# 流れてくるデータに（リアルタイム）
cleaner = OnlineBlinkCleaner(fs=500, model="blink_direct")
clean_chunk = cleaner.push(new_samples)                     # 約 0.3〜0.5 秒遅れで出てくる
```

動く例は [`examples/02_remove_blinks.py`](../../examples/02_remove_blinks.py)（記録に適用して図にする）と
[`examples/03_live_plot.py`](../../examples/03_live_plot.py)（リアルタイム表示）にあります。

## いまわかっている性質と限界

- **前頭部の電極が対象です。** ほかの部位では瞬きの波形が違うので、そのままでは使えません。
- **瞬きは完全には消えません。** 合成した信号での確認では、振幅のおよそ 15% が残りました。
- **瞬き以外の、遅くて大きな揺れも取り除きます。** それが脳活動なのかアーチファクトなのかを、モデルは区別できません。
  δ・θ 帯（およそ 8 Hz 以下）のパワーは、除去後に下がります。ゆっくりした成分を調べる用途には向きません。
- **α 帯の時間変化はよく保たれます。** α の可視化やフィードバックが、主に想定している用途です。
- **筋電も除去するモデル（`eogemg_*`）は、合成したデータでしか検証していません。** 筋電を大きく減らしますが、α も数 % 下がります。
- 医療機器ではありません。診断や治療の判断には使えません。

## 学習データ

EEGdenoiseNet（MIT License）のクリーンな脳波・眼電・筋電の区間を混ぜ合わせた、半合成のデータで学習しています。

> Zhang, H., Zhao, M., Wei, C., Mantini, D., Li, Z., & Liu, Q. (2021).
> EEGdenoiseNet: A benchmark dataset for deep learning solutions of EEG denoising.
> *Journal of Neural Engineering*, 18(5), 056057.

## 今後

- 修正版のモデルを公開し、同梱の重みを差し替えます。
- 手法と検証をまとめた論文を準備中です。公開後に [`paper/`](paper) に置き、ここから案内します。

## ライセンス

重みとコードは、このリポジトリの MIT License（[`LICENSE`](../../LICENSE)）に従います。
