"""Protocol editor: everything in the YAML, as a form. Saves to a .yaml file."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import protocol as P


class Table(QWidget):
    """Editable table with add / remove / move buttons."""

    def __init__(self, headers: list[str], rows: list[list], defaults: list) -> None:
        super().__init__()
        self.defaults = defaults
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.t = QTableWidget(0, len(headers))
        self.t.setHorizontalHeaderLabels(headers)
        self.t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.t.horizontalHeader().setStretchLastSection(True)
        self.t.setSelectionBehavior(QAbstractItemView.SelectRows)
        for r in rows:
            self.add(r)
        lay.addWidget(self.t)
        btns = QHBoxLayout()
        for text, fn in (("追加", lambda: self.add(self.defaults)), ("削除", self.remove),
                         ("↑", lambda: self.move(-1)), ("↓", lambda: self.move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch()
        lay.addLayout(btns)

    def add(self, values: list) -> None:
        r = self.t.rowCount()
        self.t.insertRow(r)
        for c, v in enumerate(values):
            self.t.setItem(r, c, QTableWidgetItem("" if v is None else str(v)))

    def remove(self) -> None:
        for r in sorted({i.row() for i in self.t.selectedIndexes()}, reverse=True):
            self.t.removeRow(r)

    def move(self, d: int) -> None:
        r = self.t.currentRow()
        if r < 0 or not 0 <= r + d < self.t.rowCount():
            return
        a, b = self.row(r), self.row(r + d)
        for c in range(self.t.columnCount()):
            self.t.setItem(r, c, QTableWidgetItem(b[c]))
            self.t.setItem(r + d, c, QTableWidgetItem(a[c]))
        self.t.setCurrentCell(r + d, 0)

    def row(self, r: int) -> list[str]:
        return [(self.t.item(r, c).text().strip() if self.t.item(r, c) else "") for c in range(self.t.columnCount())]

    def rows(self) -> list[list[str]]:
        return [self.row(r) for r in range(self.t.rowCount()) if any(self.row(r))]


class ProtocolEditor(QDialog):
    def __init__(self, protocol: P.Protocol, parent=None, title: str = "プロトコルを編集") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 640)
        self.result_protocol: P.Protocol | None = None
        self.saved_path: str | None = None
        p = protocol
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # -- basics --
        w = QWidget()
        f = QFormLayout(w)
        self.name = QLineEdit(p.name)
        self.desc = QLineEdit(p.description)
        self.reps = QSpinBox()
        self.reps.setRange(1, 500)
        self.reps.setValue(p.repetitions)
        self.order = QComboBox()
        for k, v in P.ORDERS.items():
            self.order.addItem(v, k)
        self.order.setCurrentIndex(list(P.ORDERS).index(p.order))
        self.max_repeat = QSpinBox()
        self.max_repeat.setRange(0, 100)
        self.max_repeat.setSpecialValueText("制限なし")
        self.max_repeat.setValue(p.max_repeat or 0)
        self.seed = QLineEdit("" if p.seed is None else str(p.seed))
        self.seed.setPlaceholderText("空欄 = 毎回ランダム（使った値は記録されます）")
        self.sounds = QCheckBox("フェーズの切り替わりで合図音を鳴らす")
        self.sounds.setChecked(p.sounds)
        f.addRow("名前", self.name)
        f.addRow("説明", self.desc)
        f.addRow("各条件の繰り返し回数", self.reps)
        f.addRow("順序", self.order)
        f.addRow("同じ条件の連続（完全ランダム時）", self.max_repeat)
        f.addRow("乱数シード", self.seed)
        f.addRow("", self.sounds)
        self.total = QLabel()
        f.addRow("所要時間の目安", self.total)
        tabs.addTab(w, "基本")

        # -- conditions --
        self.conds = Table(["id", "表示名", "フェーズ別の指示（phase_id=文; 区切り）"],
                           [[c.id, c.label, "; ".join(f"{k}={v}" for k, v in c.instructions.items())]
                            for c in p.conditions], ["new", "新しい条件", ""])
        tabs.addTab(self._wrap(self.conds, "条件ごとに1行。指示文の {label} が表示名に置き換わります。"), "条件")

        # -- phases --
        self.phases = Table(["id", "表示名", "秒", "参加者への指示", "合図音(1/0)", "メディアを繰り返す(1/0)",
                             "図に出す目印（秒=ラベル; …）", "注視点のみ(1/0)"],
                            [[x.id, x.label, f"{x.duration:g}", x.instruction, int(x.beep), int(x.media_loop),
                              "; ".join(f"{t:g}={lab}" for t, lab in x.markers), int(x.fixation)] for x in p.phases],
                            ["phase", "新しいフェーズ", "30", "", 1, 0, "", 0])
        tabs.addTab(self._wrap(self.phases, "1試行の流れを上から順に。{label} は条件の表示名になります。"
                                     "目印は、映像の中の出来事などフェーズ開始からの秒数（例: 8=ジャンプ）で、結果の図に縦線で出ます。"
                                     "「注視点のみ」を 1 にすると、参加者画面は黒地に ＋ だけになります（指示文と残り秒数は出ません）。"), "フェーズ")

        # -- media: one cell per condition × phase --
        self.media_values = {(c.id, ph.id): c.media.get(ph.id, ph.media) for c in p.conditions for ph in p.phases}
        w = QWidget()
        v = QVBoxLayout(w)
        note = QLabel("条件（行）× フェーズ（列）ごとに、参加者画面で再生する映像・音声ファイル（mp4 / mp3 など）。"
                      "セルを選んで「ファイルを選ぶ…」を押すか、パスを直接入力します。空欄は再生なし。")
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        v.addWidget(note)
        self.media = QTableWidget()
        self.media.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        v.addWidget(self.media)
        row = QHBoxLayout()
        pick = QPushButton("ファイルを選ぶ…")
        pick.clicked.connect(self._pick_media)
        clear = QPushButton("空にする")
        clear.clicked.connect(lambda: [i.setText("") for i in self.media.selectedItems()])
        row.addWidget(pick)
        row.addWidget(clear)
        row.addStretch()
        v.addLayout(row)
        self.media_tab = tabs.addTab(w, "メディア")
        tabs.currentChanged.connect(lambda i: self._fill_media() if i == self.media_tab else self._read_media())
        self._fill_media()

        # -- after trial --
        w = QWidget()
        v = QVBoxLayout(w)
        self.ratings = Table(["id", "質問", "形式(vas/likert)", "段階数", "左端の言葉", "右端の言葉"],
                             [[r.id, r.question, r.type, r.points, r.min_label, r.max_label]
                              for r in p.after_trial.ratings],
                             ["q", "質問", "vas", 7, "", ""])
        v.addWidget(QLabel("試行後の主観評価（なければ空に）"))
        v.addWidget(self.ratings)
        g = QFormLayout()
        self.wait_key = QComboBox()
        self.wait_key.addItems(["「次へ」を押すまで待つ", "秒数で自動的に次へ"])
        self.wait_s = QDoubleSpinBox()
        self.wait_s.setRange(0, 3600)
        self.wait_s.setSuffix(" 秒")
        if p.after_trial.wait == "key":
            self.wait_key.setCurrentIndex(0)
            self.wait_s.setValue(5)
        else:
            self.wait_key.setCurrentIndex(1)
            self.wait_s.setValue(float(p.after_trial.wait))
        self.message = QLineEdit(p.after_trial.message)
        g.addRow("次の試行へ", self.wait_key)
        g.addRow("待ち時間", self.wait_s)
        g.addRow("試行間のメッセージ", self.message)
        v.addLayout(g)
        tabs.addTab(w, "試行の後")

        # -- analysis --
        w = QWidget()
        g = QFormLayout(w)
        a = p.analysis
        self.baseline = QComboBox()
        self.baseline.setEditable(True)
        self.baseline.addItems([x.id for x in p.phases])
        self.baseline.setCurrentText(a.baseline or p.phases[0].id)
        self.bands = QLineEdit("; ".join(f"{k}={v[0]:g}-{v[1]:g}" for k, v in a.bands.items()))
        self.focus = QLineEdit(a.focus_band)
        self.fmin, self.fmax = QDoubleSpinBox(), QDoubleSpinBox()
        for s, val in ((self.fmin, a.freq_min), (self.fmax, a.freq_max)):
            s.setRange(0.5, 120)
            s.setValue(val)
            s.setSuffix(" Hz")
        self.blink = QCheckBox("アーチファクト除去モデルを使う")
        self.blink.setChecked(a.blink_removal)
        self.model = QComboBox()
        for name in P.ARTIFACT_MODELS:
            self.model.addItem(name, name)
        self.model.setCurrentIndex(max(0, self.model.findData(a.artifact_model)))
        self.notch = QLineEdit(", ".join(f"{x:g}" for x in a.notch))
        self.reject_k = QDoubleSpinBox()
        self.reject_k.setRange(0, 50)
        self.reject_k.setSpecialValueText("除外しない")
        self.reject_k.setValue(a.reject_k)
        g.addRow("基準にするフェーズ", self.baseline)
        g.addRow("帯域（名前=下-上; …）", self.bands)
        g.addRow("時間推移に使う帯域", self.focus)
        g.addRow("時間周波数図の下限", self.fmin)
        g.addRow("時間周波数図の上限", self.fmax)
        g.addRow("", self.blink)
        g.addRow("除去モデル", self.model)
        g.addRow("電源ノイズ除去 (Hz)", self.notch)
        g.addRow("体動区間の除外（k, 小さいほど厳しい）", self.reject_k)
        tabs.addTab(w, "解析")

        bb = QDialogButtonBox()
        self.save_btn = bb.addButton("名前を付けて保存…", QDialogButtonBox.AcceptRole)
        bb.addButton("保存せずに使う", QDialogButtonBox.ApplyRole).clicked.connect(lambda: self._finish(False))
        bb.addButton(QDialogButtonBox.Cancel)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(lambda: self._finish(True))
        lay.addWidget(bb)
        self.source = p.source
        self.reps.valueChanged.connect(self._update_total)
        self.phases.t.itemChanged.connect(self._update_total)
        self.conds.t.itemChanged.connect(self._update_total)
        self._update_total()

    def _read_media(self) -> None:
        """Remember what the grid holds (keyed by ids, so rows/columns can change)."""
        for r in range(self.media.rowCount()):
            for c in range(self.media.columnCount()):
                it, rh, ch = self.media.item(r, c), self.media.verticalHeaderItem(r), self.media.horizontalHeaderItem(c)
                if it and rh and ch:
                    self.media_values[(rh.data(Qt.UserRole), ch.data(Qt.UserRole))] = it.text().strip()

    def _fill_media(self) -> None:
        """Rebuild the grid from the current condition and phase tables."""
        conds = [(r[0], r[1] or r[0]) for r in self.conds.rows() if r[0]]
        phases = [(r[0], r[1] or r[0]) for r in self.phases.rows() if r[0]]
        self.media.clear()
        self.media.setRowCount(len(conds))
        self.media.setColumnCount(len(phases))
        for c, (pid, plabel) in enumerate(phases):
            h = QTableWidgetItem(plabel)
            h.setData(Qt.UserRole, pid)
            self.media.setHorizontalHeaderItem(c, h)
        for r, (cid, clabel) in enumerate(conds):
            h = QTableWidgetItem(clabel)
            h.setData(Qt.UserRole, cid)
            self.media.setVerticalHeaderItem(r, h)
            for c, (pid, _l) in enumerate(phases):
                self.media.setItem(r, c, QTableWidgetItem(self.media_values.get((cid, pid), "")))

    def _pick_media(self) -> None:
        it = self.media.currentItem()
        if it is None:
            QMessageBox.information(self, "メディア", "先に、設定したいセル（条件 × フェーズ）を選んでください。")
            return
        start = it.text() or (str(Path(self.source).parent) if self.source else "")
        path, _ = QFileDialog.getOpenFileName(
            self, "映像・音声ファイルを選ぶ", start,
            "映像・音声 (*.mp4 *.m4v *.mov *.avi *.mkv *.webm *.wmv *.ogv *.mpg *.mp3 *.wav *.m4a *.aac *.flac *.ogg);;すべて (*)")
        if path:
            it.setText(path)

    @staticmethod
    def _wrap(widget: QWidget, note: str) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        lab = QLabel(note)
        lab.setWordWrap(True)
        lab.setProperty("role", "muted")
        v.addWidget(lab)
        v.addWidget(widget)
        return w

    def _update_total(self) -> None:
        try:
            secs = sum(float(r[2]) for r in self.phases.rows())
            n = len(self.conds.rows()) * self.reps.value()
            self.total.setText(f"{n} 試行 × {secs:g} 秒 ＝ 計測だけで約 {n * secs / 60:.0f} 分（評価・休憩は別）")
        except ValueError:
            self.total.setText("—")

    def to_dict(self) -> dict:
        def pairs(text: str) -> dict[str, str]:
            out = {}
            for part in text.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    out[k.strip()] = v.strip()
            return out

        self._read_media()
        phase_ids = [r[0] for r in self.phases.rows()]
        bands = {}
        for k, v in pairs(self.bands.text()).items():
            lo, hi = v.replace("–", "-").split("-")
            bands[k] = [float(lo), float(hi)]
        return {
            "name": self.name.text().strip() or "無題のプロトコル",
            "description": self.desc.text().strip(),
            "conditions": [{"id": r[0], "label": r[1] or r[0], "instructions": pairs(r[2]),
                            "media": {pid: v for (cid, pid), v in self.media_values.items()
                                      if cid == r[0] and v and pid in phase_ids}}
                           for r in self.conds.rows()],
            "repetitions": self.reps.value(),
            "order": self.order.currentData(),
            "max_repeat": self.max_repeat.value() or None,
            "seed": int(self.seed.text()) if self.seed.text().strip() else None,
            "sounds": self.sounds.isChecked(),
            "phases": [{"id": r[0], "label": r[1] or r[0], "duration": float(r[2] or 0), "instruction": r[3],
                        "beep": r[4] not in ("0", "false", "False", "no"),
                        "media_loop": r[5] in ("1", "true", "True", "yes"),
                        "markers": [[k, v] for k, v in pairs(r[6]).items()],
                        "fixation": r[7] in ("1", "true", "True", "yes")} for r in self.phases.rows()],
            "after_trial": {
                "ratings": [{"id": r[0], "question": r[1] or r[0], "type": r[2] or "vas", "points": int(r[3] or 7),
                             "min_label": r[4], "max_label": r[5]} for r in self.ratings.rows()],
                "wait": "key" if self.wait_key.currentIndex() == 0 else self.wait_s.value(),
                "message": self.message.text(),
            },
            "analysis": {
                "baseline": self.baseline.currentText().strip() or None,
                "freq_min": self.fmin.value(), "freq_max": self.fmax.value(),
                "bands": bands, "focus_band": self.focus.text().strip(),
                "blink_removal": self.blink.isChecked(), "artifact_model": self.model.currentData(),
                "notch": [float(x) for x in self.notch.text().replace("、", ",").split(",") if x.strip()],
                "reject_k": self.reject_k.value(),
            },
        }

    def _finish(self, save: bool) -> None:
        try:
            p = P.from_dict(self.to_dict())
        except (P.ProtocolError, ValueError) as e:
            QMessageBox.warning(self, "プロトコルの誤り", str(e))
            return
        if save:
            # new protocols go to the user's protocol folder, which the app lists at start-up
            start = self.source
            if not start or Path(start).parent == P.builtin_protocols()[0].parent:
                P.user_protocol_dir().mkdir(parents=True, exist_ok=True)
                name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in self.name.text().strip()) or "protocol"
                start = str(P.user_protocol_dir() / f"{name}.yaml")
            path, _ = QFileDialog.getSaveFileName(self, "プロトコルを保存", start, "YAML (*.yaml *.yml)")
            if not path:
                return
            p.save(path)
            p.source = path
            self.saved_path = path
        self.result_protocol = p
        self.accept()
