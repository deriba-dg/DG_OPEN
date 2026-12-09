# このリポジトリへの追加・変更

DG_OPEN は、TUNE デバイスを使ういろいろなコード（実験、脳波アート、認知タスクなど）を置く場所です。

## 構成

```
README.md                  全体の案内とプロジェクト一覧
LICENSE                    MIT License（リポジトリ全体）
THIRD_PARTY_NOTICES.md     同梱物・依存ライブラリのライセンス
docs/                      プロジェクトをまたぐ文書（自分でコードを書くための手引きなど）
examples/                  数十行で動く最小の例
projects/
  <プロジェクト名>/        1 プロジェクト 1 フォルダ。それだけで動かせるようにする
```

## 新しいプロジェクトを足すとき

1. `projects/<名前>/` を作る（英小文字とハイフン。例: `eeg-art`, `cognitive-tasks`）
2. その中に `README.md` を置く: 何をするものか、必要なもの、動かし方、既知の制限
3. デバイス接続や瞬き除去は、`tune_experiment` の部品を使えます
   - Python: `pyproject.toml` の依存に `tune-experiment` を書き、`pip install -e projects/tune-experiment` で入れる
   - ほかの言語: [`docs/writing-your-own-code.md`](docs/writing-your-own-code.md) の通信仕様を参照
4. ルートの `README.md` のプロジェクト一覧に 1 行足す
5. 新しく同梱するもの（モデル、画像、音、フォントなど）があれば、ライセンスを確認して `THIRD_PARTY_NOTICES.md` に書く

## 入れてはいけないもの

- **計測データ**（参加者の脳波、評価、ID の対応表など）。`data/` は Git の対象外にしてあります
- **パスワード、API キー、トークン、接続先の設定ファイル**
- **再配布できない素材**（ライセンスの不明な映像・音・画像）。入手方法とクレジットを書くにとどめます

## 変更を出す

- 書き込みできるのは、リポジトリの管理者が許可したメンバーだけです。それ以外の方は、フォークして Pull Request を送ってください
- Python のプロジェクトは、可能ならテストを付けてください（`projects/tune-experiment` は `pytest` で 40 件以上）
- 表示用の文言は日本語、コード内のコメントは英語を基本にしています（厳密な決まりではありません）
