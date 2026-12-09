# DG_OPEN

TUNE デバイス（前頭部・単チャネルの脳波計）を使うためのオープンソースのコード集です。
そのまま使えるアプリと、自分でプログラムを書くための部品・例・手引きを置いています。

## プロジェクト

| プロジェクト | 内容 | 状態 |
|---|---|---|
| [`projects/tune-experiment`](projects/tune-experiment) | 実験の実行と解析のデスクトップアプリ。条件 × 繰り返しのブロックデザイン（官能評価、映像の比較など）を組み立てて計測し、時間周波数解析・帯域パワーの推移・瞬きを、その場で、また参加者をまたいで表示します | 利用可 |

今後、脳波を使ったアートや認知タスクなどを追加していく予定です。

## モデル

| モデル | 内容 | 状態 |
|---|---|---|
| [`models/artifact-removal`](models/artifact-removal) | 単チャネルの脳波から瞬き・筋電を取り除く、機械学習によるアーチファクト除去モデル | 開発中のプロトタイプ |

## 使い始める

必要なもの: [Python](https://www.python.org/downloads/) 3.10 以上と [Git](https://git-scm.com/downloads)。
デバイスがなくても、疑似脳波（デモ）で一通り試せます。

**macOS / Linux**（ターミナル）

```bash
git clone https://github.com/deriba-dg/DG_OPEN.git
cd DG_OPEN
python3 -m venv .venv
.venv/bin/python -m pip install -e projects/tune-experiment
.venv/bin/tune-experiment
```

**Windows**（PowerShell）

```powershell
git clone https://github.com/deriba-dg/DG_OPEN.git
cd DG_OPEN
py -m venv .venv
.venv\Scripts\python -m pip install -e projects/tune-experiment
.venv\Scripts\tune-experiment
```

- 2 回目以降は、`DG_OPEN` フォルダで最後の 1 行（起動）だけ実行します。
- 新しい版にするには、`DG_OPEN` フォルダで `git pull` を実行します。起動時にエラーが出たら、4 行目（`pip install …`）をもう一度実行してください。
- Git を使わない場合は、このページの緑の「Code」ボタン →「Download ZIP」で取得し、展開したフォルダで 3 行目以降を実行します。
- アプリの使い方は [`projects/tune-experiment`](projects/tune-experiment) の README にあります。
- 不具合や要望は、このリポジトリの Issues に書いてください。

## 自分でコードを書く

- [`docs/writing-your-own-code.md`](docs/writing-your-own-code.md) — デバイスの通信仕様、部品の使い方、気をつけること
- [`examples/`](examples) — 数十行で動く最小の例。上の手順のあと、たとえば次のように動かします（`--demo` はデバイスなし）

```bash
.venv/bin/python examples/01_read_stream.py --demo
```

## お知らせ

- **アーチファクト除去モデルは、開発中のプロトタイプです。** 同梱している重みは旧バージョンで、修正版を準備中です（[`models/artifact-removal`](models/artifact-removal)）。
- 医療機器ではありません。研究・教育・デモのためのソフトウェアです。

## 追加・変更

構成と、プロジェクトを足すときの手順は [`CONTRIBUTING.md`](CONTRIBUTING.md) にあります。

## ライセンス

MIT License（[`LICENSE`](LICENSE)）。Copyright (c) 2026 DERIGINO Inc.
同梱物と依存ライブラリのライセンスは [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) にまとめています。
