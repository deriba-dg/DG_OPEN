# TUNE-experiment

（[DG_OPEN](../../README.md) のプロジェクトの 1 つ。パッケージ名は `tune_experiment`、起動コマンドは `tune-experiment`）

TUNE 脳波計（単チャネル・前頭部・500 Hz）を使った実験と解析のための、オープンソースのデスクトップアプリです。
大学や企業の研究者が、プログラムを書かずにブロックデザインの実験（例: 食品の官能評価）を組み立てて実行でき、
しかも中身はすべて Python なので、自分の研究に合わせて書き換えられることを目指しています。

- 「事前安静 → 試食 → 事後安静 → 主観評価」のような **1 試行の流れ** を、フェーズごとの秒数・指示文つきで定義
- **条件 × 繰り返し回数**（例: 食品A・食品B・水 × 各 10 回）を **自動でランダマイズ**（シードは記録に残る）
- 計測中の **一時停止・フェーズのスキップ・試行のやり直し・中止** に対応
- 参加者用の画面（2 台目のモニタで全画面）に指示文・残り秒数・評価スライダーを表示、フェーズの切り替えで合図音
- **試行が終わるたびに結果を更新**: 条件ごとの平均の時間周波数図、α（など）の推移、フェーズごとの平均、主観評価
- データは **TUNE と同じ `time,voltage` 形式の CSV** と、イベント・試行の表で保存。図は PNG / PDF、数値は CSV
- **映像・音声の提示**: 条件ごとに mp4 / mp3 などを割り当てて、参加者画面で再生（例: 条件A＝映像A、条件B＝映像B）
- **アーチファクト除去モデル** を搭載（瞬き用・瞬き＋筋電用、直接推定・引き算方式の 4 種。PyTorch 不要）。結果は **除去あり／なしを並べて** 表示

| 準備（信号の確認・プロトコル） | 計測 |
|---|---|
| ![準備画面](docs/setup.png) | ![計測画面](docs/run.png) |

| 結果（1 人ぶん） | 蓄積（全参加者） |
|---|---|
| ![結果画面](docs/results.png) | ![蓄積画面](docs/group.png) |

画面はデモ（疑似脳波）で撮ったものです。

## インストール

Python 3.10 以上（Windows / macOS / Linux）。

```bash
git clone https://github.com/deriba-dg/DG_OPEN.git
cd DG_OPEN
python -m venv .venv
# Windows: .venv\Scripts\activate   macOS/Linux: source .venv/bin/activate
pip install -e projects/tune-experiment
tune-experiment              # アプリが起動します
```


Bluetooth は [bleak](https://github.com/hbldh/bleak) 経由で、OS 標準の Bluetooth を使います（ドングル不要）。
デバイスがなくても「デモ（疑似脳波）」で一通り試せます。

## 使い方

1. **準備** — デバイスを「探す」→「接続」（またはデモ）。信号が OK になったことを確認。
   波形は上が除去なし、下が除去あり（縦軸は共通）（約 0.3〜0.5 秒遅れで速報値を描き、約 1 秒後に、解析と同じ精度の推定で描き直します）。
   波形の表示フィルタは選べます（ハイパス 0.5 / 1 / 2 Hz、ローパス 45 / 30 Hz / なし、50・60 Hz ノッチは常時。表示だけに掛かり、記録と解析には影響しません）。
   波形・スペクトルとも、横軸と縦軸の範囲を選べます（縦軸は「自動（可変）」か固定）。
   右のスペクトルは直近 10 秒の Welch 法（Hann 窓・50 % 重なり、窓の長さは選択可）で、ゼロ埋めにより 0.1 Hz 刻みで描きます。
   プロトコルを選び、参加者 ID と保存先を入れる。プロトコルは「＋ 新規作成…」でひな形から作るか、「編集…」で選択中のものを変更します。
   保存したプロトコルは `ホーム/TUNE-experiment/protocols/` に入り、次回から一覧に出ます。
2. **計測** — 「参加者画面を開く」→「開始」。順序の確認が出ます。
   計測中は 一時停止（再開するとそのフェーズを最初からやり直し）／フェーズをスキップ／中止（ここまでを保存するか、記録ごと破棄するかを選べます）。
   試行の後は評価 → 「次の試行へ」、うまくいかなかった試行は「この試行をやり直す」（同じ条件をすぐもう一度）。
3. **結果** — 試行が終わるたびに更新。時間に沿った図（時間周波数、帯域パワーの推移）は横長のパネルを縦に並べ、
   映像を見せたフェーズの上には映像の静止画を並べて「何秒に何が映っていたか」を示します。推移の図には、その人がいつ瞬きしたか（1 行 = 1 試行）も出ます。
   帯域パワーの推移は、α（プロトコルで指定した帯域）に加えて δ・θ・β のタブがあります。蓄積タブでも帯域を切り替えられます。
   条件平均と、各試行の結果を切り替えて見られます。
   終了すると記録フォルダの `results/` に図と数値が保存されます。過去の記録は「ファイル → 記録を開いて解析…」。

## 展示・学会デモ：参加者をまたいで結果を蓄積する

同じ保存先に、同じプロトコルで何人も計測していくと、結果画面の「蓄積（全参加者）」タブに全員ぶんの集計が出ます。
1 人終わるたびに自動で更新され、その人自身の結果（ほかのタブ）と並べて見せられます。

- **瞬き**: 全参加者の全試行を 1 行ずつ並べた図（どの時刻に瞬いたか）と、時刻ごとの瞬きの頻度
- **帯域パワー（α など）の推移**: 参加者間の平均 ± SEM。細い線が今回の参加者
- **時間周波数図**: 参加者平均（タブ右上の切り替え）
- 図は `<保存先>/_group_<プロトコル名>/` に PNG / PDF で保存されます

使い方:

1. 「1. 準備」の「参加者 ID を自動で振る」にチェック（P001, P002 … と自動で進みます）
2. 映像の中の出来事など、図に縦線で出したい時刻は、プロトコルの「編集…」→「フェーズ」タブの
   「図に出す目印」に `8=ジャンプ` のように書きます（フェーズ開始からの秒数=ラベル。YAML では `markers: [[8, ジャンプ]]`）
3. あとは 1 人ずつ「開始」するだけです

集計に入るのは、同じ保存先にあって、プロトコル名・フェーズ構成・解析設定が同じ記録です。
デモ用の保存先は本番の実験と分けてください（練習の記録を混ぜたくないときは、新しい保存先を選びます）。
中止して破棄した記録は入りません。集計の中身は `src/tune_experiment/group.py` にあります。

## プロトコル（YAML）

アプリの「編集…」でも、テキストエディタでも編集できます。例: `src/tune_experiment/protocols/food_tasting_3conditions.yaml`

```yaml
name: 食品A・B・なしの比較（各10回）
conditions:
  - {id: A, label: 食品A}
  - {id: B, label: 食品B}
  - id: none
    label: 水
    instructions: {during: 水を口に含んでください。}   # 条件ごとの指示の差し替え（任意）
repetitions: 10          # 各条件の回数
order: block_random      # block_random / random / fixed / sequential
max_repeat: 2            # random のとき同じ条件が続く最大数
seed: null               # null = 毎回ランダム（使った値は session.json に記録）
phases:
  - {id: pre,    label: 事前安静, duration: 30, instruction: 目を閉じて、楽にしてください。}
  - {id: during, label: 試食,     duration: 20, instruction: "{label}を口に含んでください。"}
  - {id: post,   label: 事後安静, duration: 30, instruction: 目を閉じて、楽にしてください。}
after_trial:
  ratings:
    - {id: liking, question: おいしさ, type: vas, min_label: まったくおいしくない, max_label: とてもおいしい}
    - {id: intensity, question: 味の強さ, type: likert, points: 7}
  wait: key              # key = 「次へ」で進む / 数字 = その秒数で自動
analysis:
  baseline: pre          # dB 変化の基準にするフェーズ
  bands: {theta: [4, 8], alpha: [8, 13], beta: [13, 30]}
  focus_band: alpha      # 時間推移の折れ線に使う帯域
  blink_removal: true
  notch: [50, 60]
  reject_k: 8            # 体動区間の除外（小さいほど厳しい、0 で無効）
```

### 映像・音声を見せる（聞かせる）

条件ごとに、どのフェーズで何を再生するかを書きます。例: `projects/tune-experiment/examples/video_comparison/protocol.yaml`

アプリに最初から入っている「映像視聴比較（A・B 各2回）」は、開眼安静 5 秒 → 視聴 5 秒 → 開眼安静 5 秒を
2 条件 × 2 回（約 1 分）行う短い例です。使う映像の入手方法は、同じフォルダの `README.md` にあります。

```yaml
conditions:
  - {id: A, label: 映像A, media: {watch: A.mp4}}    # フェーズ id: ファイル
  - {id: B, label: 映像B, media: {watch: B.mp4}}
phases:
  - {id: pre,   label: 事前安静, duration: 20, instruction: 楽にしてください。}
  - {id: watch, label: 視聴,     duration: 30, beep: false}
  - {id: post,  label: 事後安静, duration: 20, instruction: 楽にしてください。}
```

- アプリでは「編集…」→「メディア」タブで、条件 × フェーズの表のセルを選んで「ファイルを選ぶ…」
- ファイルは **プロトコルの YAML と同じフォルダからの相対パス**（または絶対パス）。開始時に存在を確認します
- フェーズ側に `media: "{id}.mp4"` と書けば、条件ごとに書かなくても `A.mp4` / `B.mp4` が使われます
- 映像は参加者画面いっぱいに表示。音声ファイル（mp3 / wav / m4a …）は指示文を表示したまま再生
- フェーズの秒数が来たら再生を止めます。短いファイルを繰り返すには `media_loop: true`
- 再生開始は `events.csv` に `media_start`（再生を指示した時点のサンプル位置）として記録されます
- 対応する形式は OS のコーデックに依存します（H.264 の mp4 と mp3 は Windows / macOS とも標準で再生可）

フェーズに `fixation: true` を付けると、参加者画面は黒地に注視点（＋）だけになります（指示文と残り秒数は出ません）。

| order | 意味 |
|---|---|
| `block_random` | 各ブロックに全条件が 1 回ずつ、ブロック内の順はランダム（時間的な偏りが出にくい。既定） |
| `random` | 全試行を完全にランダム（`max_repeat` で連続の上限） |
| `fixed` | 書いた順に交互（A, B, C, A, B, C …） |
| `sequential` | 条件ごとにまとめて（A × n → B × n …） |

## 記録されるもの

```
<保存先>/<参加者ID>_<日時>/
  eeg.csv         time,voltage（開始からの秒, µV）— TUNE アプリの CSV と同じ列
  events.csv      sample,time,trial,condition,phase,event,detail（フェーズ開始・終了、一時停止、評価 …）
  trials.csv      試行ごと: 条件、状態（complete / skipped / redo / incomplete）、各フェーズの開始・終了サンプル、評価
  protocol.yaml   実行したプロトコルそのもの
  session.json    参加者、デバイス、シード、試行順、バージョン、開始・終了時刻
  results/        tfr / timecourse / phase_means（PNG・PDF）、metrics.csv、summary.json、summary.npz
                  （いずれも瞬き除去あり／なしの両方を含む。metrics.csv は blink_removal 列で区別）
```

ファイルは計測中に逐次書き込まれるので、途中でアプリが落ちてもそこまでのデータは残ります。

## 解析の中身（`src/tune_experiment/analysis.py`）

試行ごとに、フェーズ全体 ± 2 秒の区間で:

1. **瞬き除去**: TUNE の残差型 1D U-Net（EEGdenoiseNet で学習、2 秒窓・50 % 重なり）。フェーズごとの瞬き回数も出します
2. 50 / 60 Hz ノッチ、0.5 Hz ハイパス、250 Hz にダウンサンプル
3. **Morlet ウェーブレット**でパワー（1–40 Hz、1 Hz 刻み、n_cycles = max(3, f/2)）、0.25 秒ごとに平均
4. **体動の除外**: 広帯域パワーが基準フェーズの median + k·MAD（かつ中央値の 4 倍）を超えた時間を ±0.5 秒除外
5. フェーズごとの帯域パワー（µV²）と、基準フェーズからの変化（dB）

`blink_removal: true` のときは、2〜5 を **瞬き除去なしの信号でも** 行い、図と表に左右に並べて出します
（瞬き除去が結果をどれだけ変えているかを確認するため）。

条件ごとに: 各試行で基準フェーズの平均に対する比をとって平均し dB に（時間周波数図）。
帯域パワーは 1 秒の移動平均で dB にし、試行間の平均 ± SEM（推移の図）。やり直した試行は除きます。

## アーチファクト除去モデル

準備画面の「アーチファクト除去モデル」で選びます。選んだモデルは、準備画面の波形（除去あり）と、計測後の解析の両方に使われ、
記録の `protocol.yaml`（`analysis.artifact_model`）に残ります。

| 名前 | 除去するもの | 出力 |
|---|---|---|
| `blink_direct`（既定） | 瞬き | クリーンな信号を直接推定 |
| `blink_residual` | 瞬き | 瞬き成分を推定して引き算 |
| `eogemg_direct` | 瞬き＋筋電 | クリーンな信号を直接推定 |
| `eogemg_residual` | 瞬き＋筋電 | アーチファクト成分を推定して引き算 |

> **機械学習によるアーチファクト除去モデルで、現在開発中のプロトタイプです。** 同梱している重みは旧バージョンで、修正版を準備中です。
> モデルの説明は、リポジトリ直下の [`models/artifact-removal`](../../models/artifact-removal) にあります。
> それまでは、除去後の結果を除去なしの結果と見比べて使ってください（アプリは両方を並べて表示します）。

4 つとも同じ構造（1D U-Net、2 秒窓・256 Hz）で、EEGdenoiseNet のデータで学習したものです。
PyTorch なしで動くように重みだけを変換して同梱しています。
どの方式でも、内部では「取り除いた成分（入力 − クリーン）」を使い、瞬きの回数はそこから数えます。

知られている性質:

- 瞬き以外の、遅くて大きな揺れも取り除きます。δ・θ 帯のパワーは除去後に下がります。
- α の時間変化はよく保たれます。α の可視化が主な用途です。
- 筋電も除去するモデル（eogemg_*）は、合成データでの検証のみです。

## 自分で解析する

```python
from tune_experiment.io import load_session
from tune_experiment.analysis import analyze_session

s = load_session("data/P01_20261201-101500")
s.eeg, s.fs, s.trials          # numpy 配列、500、試行の表
raw = s.to_mne()               # MNE-Python の Raw（フェーズが注釈に入る。pip install mne が必要）

s, results, summary = analyze_session("data/P01_20261201-101500")   # results/ を作り直す
```

コマンドラインからも:

```bash
tune-experiment analyze data/P01_*        # まとめて再解析
tune-experiment simulate --reps 10        # デモ信号でプロトコルを最後まで高速に実行（解析の確認用）
```

部品として使う方法と最小の例は、リポジトリ直下の [`docs/writing-your-own-code.md`](../../docs/writing-your-own-code.md) と
[`examples/`](../../examples) にあります。

## 書き換えたいときの入口

| やりたいこと | ファイル |
|---|---|
| 実験の流れ・条件・回数・指示文 | プロトコル YAML（またはアプリの「編集…」） |
| 解析の方法（帯域、正規化、除外基準など） | `src/tune_experiment/analysis.py`, `processing/tfr.py` |
| 図の見た目 | `src/tune_experiment/plots.py`（色は `colors.py`。アプリの配色と共通） |
| 計測の進め方（一時停止の挙動など） | `src/tune_experiment/session.py`（GUI から独立。テストあり） |
| 別のデバイス | `src/tune_experiment/device/`（`Device` を継承して `start / stop` と `_push(samples)`） |
| 画面 | `src/tune_experiment/gui/` |

## 注意

- **医療機器ではありません。** 研究・教育・デモ用のソフトウェアです。診断や治療の判断には使えません。
- 人を対象に計測する場合は、所属機関の倫理審査と、参加者の同意・データ管理のルールに従ってください。
  記録は指定した保存先のフォルダにだけ保存され、外部には送信されません。

- **咀嚼・嚥下は筋電として大きく入ります。** 特に β 帯以上は試食中の値を脳活動として解釈しないでください。
  例のプロトコルは「口に含んで噛まずに静かに」としています。体動の除外は控えめな設定です（`reject_k`）。
- **時刻の精度**: フェーズの長さはサンプル数で数えるので記録上は正確です。参加者画面の表示や映像・音声の開始は、
  データに対して Bluetooth の遅延と再生開始の遅れ（合わせて数十〜百数十 ms 程度）だけ遅れます。
  ミリ秒単位の刺激同期が必要な実験（ERP など）には向きません。
- **単チャネル・前頭部**の計測です。部位比較やソース推定はできません。
- VAS のスライダーは中央から始まります（アンカー効果が気になる場合は `gui/widgets.py` で変更できます）。
- 筋電も除去するモデル（eogemg_*）は、合成データでの検証のみです。脳波まで削っていないか、除去なしの結果と見比べてください。

## 開発

```bash
pip install -e "projects/tune-experiment[dev]"     # リポジトリ直下で
cd projects/tune-experiment
pytest                 # 41 件: パケット解析、プロトコル、セッション、瞬き除去、解析、GUI（オフスクリーン）
```

## ライセンス

MIT License（リポジトリ直下の [`LICENSE`](../../LICENSE)）。同梱しているアーチファクト除去モデルの重みと、依存ライブラリのライセンスは
[`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md) にまとめています。
