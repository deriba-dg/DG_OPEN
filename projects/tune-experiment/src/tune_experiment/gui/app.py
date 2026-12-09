"""Main window: 1. 準備 (device, protocol, participant) → 2. 計測 → 3. 結果.

Data path: a 40 ms timer reads whatever the device delivered, feeds it to the
session engine (which records it and advances the protocol), and to the live
views. When a trial ends it is analysed in a background thread as soon as 2 s
of data past its end exist, and the results page updates.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSplitter, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import __version__
from .. import protocol as P
from ..analysis import PAD_S, analyze_session, analyze_trial, save_results
from ..device.simulated import SimulatedDevice
from ..group import aggregate, save_group
from ..processing.blink import MODELS
from ..recorder import Recorder
from ..session import DONE, PAUSED, PHASE, RATING, WAITING, SessionEngine
from .participant import ParticipantWindow
from .protocol_diagram import ProtocolDiagram
from .protocol_editor import ProtocolEditor
from .results_page import ResultsPage
from . import theme
from .widgets import Cue, LiveView, RatingWidget

STATUS_MARK = {"pending": "　", "running": "▶", "complete": "✓", "skipped": "✓ (短縮)", "redo": "↺ やり直し",
               "incomplete": "✕ 中断"}


def default_out_dir() -> str:
    return str(Path.home() / "TUNE-experiment" / "data")


def scrollable(page: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.NoFrame)
    area.setWidget(page)
    area.page = page
    return area


class SetupPage(QWidget):
    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)

        # 1. device
        g = QGroupBox("1. デバイス")
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.kind_ble = QRadioButton("TUNE デバイス（Bluetooth）")
        self.kind_sim = QRadioButton("デモ（疑似脳波）")
        self.kind_ble.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.kind_ble)
        grp.addButton(self.kind_sim)
        row.addWidget(self.kind_ble)
        row.addWidget(self.kind_sim)
        row.addSpacing(20)
        self.scan_btn = QPushButton("探す")
        self.scan_btn.clicked.connect(win.scan_devices)
        self.devices = QComboBox()
        self.devices.setMinimumWidth(220)
        self.connect_btn = QPushButton("接続")
        self.connect_btn.clicked.connect(win.toggle_device)
        row.addWidget(self.scan_btn)
        row.addWidget(self.devices)
        row.addWidget(self.connect_btn)
        row.addStretch()
        v.addLayout(row)
        self.dev_status = QLabel("未接続")
        self.dev_status.setProperty("role", "muted")
        mrow = QHBoxLayout()
        mrow.addWidget(self.dev_status, 1)
        mrow.addWidget(QLabel("アーチファクト除去モデル"))
        self.model = QComboBox()
        for name, (label, _target) in MODELS.items():
            self.model.addItem(label, name)
        self.model.setToolTip("下の波形と、計測後の解析の両方に使います。筋電除去モデルは合成データでのみ検証されています。")
        self.model.currentIndexChanged.connect(lambda _i: win.model_changed(self.model.currentData()))
        mrow.addWidget(self.model)
        v.addLayout(mrow)
        self.live = LiveView(compare=True)  # without / with blink removal, one above the other
        self.live.setProperty("role", "plain")  # already inside the group's card
        self.live.layout().setContentsMargins(0, 4, 0, 0)
        self.live.setMinimumHeight(260)
        self.live.setMaximumHeight(360)
        v.addWidget(self.live)
        lay.addWidget(g, 3)
        self.kind_sim.toggled.connect(lambda on: (self.scan_btn.setEnabled(not on), self.devices.setEnabled(not on)))

        # 2. protocol
        g = QGroupBox("2. プロトコル")
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.proto_combo = QComboBox()
        for f in P.builtin_protocols() + P.user_protocols():
            try:
                self.proto_combo.addItem(P.load(f).name, str(f))
            except P.ProtocolError:
                pass
        self.proto_combo.currentIndexChanged.connect(lambda _i: win.load_protocol(self.proto_combo.currentData()))
        new_btn = QPushButton("＋ 新規作成…")
        new_btn.setToolTip("ひな形から新しいプロトコルを作ります")
        new_btn.clicked.connect(win.new_protocol)
        edit_btn = QPushButton("編集…")
        edit_btn.setToolTip("選択中のプロトコルを変更します（別名で保存すると新しいプロトコルになります）")
        edit_btn.clicked.connect(win.edit_protocol)
        open_btn = QPushButton("ファイルから開く…")
        open_btn.clicked.connect(win.open_protocol_file)
        row.addWidget(self.proto_combo, 1)
        row.addWidget(new_btn)
        row.addWidget(edit_btn)
        row.addWidget(open_btn)
        v.addLayout(row)
        self.diagram = ProtocolDiagram()
        v.addWidget(self.diagram)
        self.proto_summary = QLabel("")
        self.proto_summary.setWordWrap(True)
        self.proto_summary.setTextFormat(Qt.RichText)
        v.addWidget(self.proto_summary)
        lay.addWidget(g, 2)

        # 3. participant & output
        g = QGroupBox("3. 参加者と保存先")
        f = QFormLayout(g)
        self.participant = QLineEdit()
        self.participant.setPlaceholderText("例: P01")
        self.note = QLineEdit()
        self.note.setPlaceholderText("任意のメモ（記録に残ります）")
        out_row = QHBoxLayout()
        self.out_dir = QLineEdit(win.settings.value("out_dir", default_out_dir()))
        browse = QPushButton("選ぶ…")
        browse.clicked.connect(self._browse)
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(browse)
        self.auto_id = QCheckBox("参加者 ID を自動で振る（P001, P002 …）— 展示・学会デモ向け")
        self.auto_id.setChecked(str(win.settings.value("auto_id", "false")).lower() == "true")
        self.auto_id.toggled.connect(win.auto_id_changed)
        f.addRow("参加者 ID", self.participant)
        f.addRow("", self.auto_id)
        f.addRow("メモ", self.note)
        f.addRow("保存先", out_row)
        lay.addWidget(g)

        go = QPushButton("計測画面へ →")
        go.setProperty("kind", "primary")
        go.clicked.connect(lambda: win.tabs.setCurrentIndex(1))
        lay.addWidget(go, alignment=Qt.AlignRight)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "保存先", self.out_dir.text())
        if d:
            self.out_dir.setText(d)


class RunPage(QWidget):
    def __init__(self, win: "MainWindow") -> None:
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)

        grid = QGridLayout()
        self.l_trial, self.l_cond, self.l_phase, self.l_remain = QLabel("—"), QLabel("—"), QLabel("—"), QLabel("")
        for col, (name, w) in enumerate((("試行", self.l_trial), ("条件", self.l_cond), ("フェーズ", self.l_phase),
                                         ("残り", self.l_remain))):
            cap = QLabel(name)
            cap.setProperty("role", "caption")
            grid.addWidget(cap, 0, col)
            w.setProperty("role", "timer" if w is self.l_remain else "value")
            grid.addWidget(w, 1, col)
        lv.addLayout(grid)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFormat("")
        lv.addWidget(self.progress)

        self.instruction = QLabel("")
        self.instruction.setWordWrap(True)
        self.instruction.setProperty("role", "instruction")
        self.instruction.setMinimumHeight(80)
        cap = QLabel("参加者に表示中の指示")
        cap.setProperty("role", "caption")
        lv.addWidget(cap)
        lv.addWidget(self.instruction)

        btns = QHBoxLayout()
        self.b_start = QPushButton("開始")
        self.b_pause = QPushButton("一時停止")
        self.b_skip = QPushButton("フェーズをスキップ")
        self.b_next = QPushButton("次の試行へ")
        self.b_redo = QPushButton("この試行をやり直す")
        self.b_stop = QPushButton("中止…")
        self.b_start.setProperty("kind", "primary")
        self.b_stop.setProperty("kind", "danger")
        for b, fn in ((self.b_start, win.start_session), (self.b_pause, win.toggle_pause),
                      (self.b_skip, win.skip_phase), (self.b_next, win.next_trial), (self.b_redo, win.redo_trial),
                      (self.b_stop, win.stop_session)):
            b.clicked.connect(fn)
            btns.addWidget(b)
        lv.addLayout(btns)

        prow = QHBoxLayout()
        self.b_pwin = QPushButton("参加者画面を開く")
        self.b_pwin.clicked.connect(win.toggle_participant_window)
        self.c_full = QCheckBox("全画面（2台目のモニタがあればそちら）")
        self.c_full.setChecked(True)
        self.c_count = QCheckBox("残り秒数を参加者にも表示")
        self.c_count.setChecked(True)
        self.c_count.toggled.connect(lambda on: setattr(win.pwin, "show_countdown", on) if win.pwin else None)
        prow.addWidget(self.b_pwin)
        prow.addWidget(self.c_full)
        prow.addWidget(self.c_count)
        prow.addStretch()
        lv.addLayout(prow)

        self.rating_area = QVBoxLayout()
        lv.addLayout(self.rating_area)
        self.rating_widget = None
        lv.addStretch()
        self.live = LiveView()
        self.live.setMinimumHeight(190)
        lv.addWidget(self.live)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        cap = QLabel("試行の順序")
        cap.setProperty("role", "caption")
        rv.addWidget(cap)
        self.trial_list = QListWidget()
        rv.addWidget(self.trial_list)
        split.addWidget(right)
        split.setSizes([900, 260])
        lay.addWidget(split)

    def show_ratings(self, ratings, on_submit) -> None:
        self.clear_ratings()
        self.rating_widget = RatingWidget(ratings)
        self.rating_widget.submitted.connect(on_submit)
        self.rating_area.addWidget(self.rating_widget)

    def clear_ratings(self) -> None:
        if self.rating_widget is not None:
            self.rating_widget.setParent(None)
            self.rating_widget.deleteLater()
            self.rating_widget = None


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"TUNE-experiment {__version__}")
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        self.resize(min(1240, avail.width() - 40) if avail else 1240, min(900, avail.height() - 60) if avail else 860)
        # remembered between runs: last protocol and output folder
        # (TUNE_EXPERIMENT_SETTINGS=<file> keeps them in that file instead; the tests use it)
        custom = os.environ.get("TUNE_EXPERIMENT_SETTINGS")
        self.settings = QSettings(custom, QSettings.IniFormat) if custom else QSettings("TUNE", "TUNE-experiment")
        self.device = None
        self.protocol: P.Protocol | None = None
        self.engine: SessionEngine | None = None
        self.chunks: list[np.ndarray] = []  # everything recorded in this session (mirror of eeg.csv)
        self.pending: list[dict] = []  # trials waiting for 2 s of data past their end
        self.futures: list[tuple[str, Future]] = []
        self.results: dict[int, object] = {}
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.scan_pool = ThreadPoolExecutor(max_workers=1)
        self.scan_future: Future | None = None
        self.finalize = False
        self.discarding = False
        self.pwin: ParticipantWindow | None = None
        self.cue = Cue()
        self._tick = 0

        self.tabs = QTabWidget()
        self.setup = SetupPage(self)
        self.run_page = RunPage(self)
        self.results_page = ResultsPage()
        # the pages scroll when the window is lower than their content, so the window
        # can always be made to fit the screen (e.g. a 13-inch laptop)
        self.tabs.addTab(scrollable(self.setup), "1. 準備")
        self.tabs.addTab(scrollable(self.run_page), "2. 計測")
        self.tabs.addTab(self.results_page, "3. 結果")
        self.setCentralWidget(self.tabs)
        self._menus()

        last = self.settings.value("protocol")
        if last and Path(last).exists() and self.setup.proto_combo.findData(last) < 0:
            self.load_protocol(last)
        else:
            self.load_protocol(self.setup.proto_combo.currentData())

        self.results_page.group_btn.clicked.connect(self.update_group)
        self.auto_id_changed(self.setup.auto_id.isChecked())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(40)
        self.update_controls()

    # -- menus -----------------------------------------------------------------
    def _menus(self) -> None:
        m = self.menuBar().addMenu("ファイル")
        a = QAction("記録を開いて解析…", self)
        a.triggered.connect(self.open_session)
        m.addAction(a)
        a = QAction("新しいプロトコル…", self)
        a.triggered.connect(self.new_protocol)
        m.addAction(a)
        a = QAction("プロトコルを開く…", self)
        a.triggered.connect(self.open_protocol_file)
        m.addAction(a)
        m.addSeparator()
        a = QAction("終了", self)
        a.triggered.connect(self.close)
        m.addAction(a)
        h = self.menuBar().addMenu("ヘルプ")
        a = QAction("TUNE-experiment について", self)
        a.triggered.connect(lambda: QMessageBox.about(
            self, "TUNE-experiment", f"TUNE-experiment {__version__}\nTUNE 脳波計のためのオープンソース実験・解析ソフトウェア\n"
                              "MIT License"))
        h.addAction(a)

    # -- device ----------------------------------------------------------------
    def scan_devices(self) -> None:
        if self.scan_future and not self.scan_future.done():
            return
        from ..device import scan
        self.setup.dev_status.setText("探しています…（5 秒）")
        self.setup.scan_btn.setEnabled(False)
        self.scan_future = self.scan_pool.submit(scan, 5.0)

    def toggle_device(self) -> None:
        if self.device is not None:
            if self.engine and self.engine.state != DONE:
                QMessageBox.warning(self, "計測中", "計測中は切断できません。先に中止してください。")
                return
            self.device.stop()
            self.device = None
            self.setup.connect_btn.setText("接続")
            self.setup.dev_status.setText("未接続")
            self.update_controls()
            return
        if self.setup.kind_sim.isChecked():
            speed = float(os.environ.get("TUNE_EXPERIMENT_SIM_SPEED", "1"))
            ids = [c.id for c in self.protocol.conditions] if self.protocol else []
            self.device = SimulatedDevice(speed=speed, condition_ids=ids)
        else:
            addr = self.setup.devices.currentData()
            if not addr:
                QMessageBox.information(self, "デバイス", "先に「探す」でデバイスを選んでください。")
                return
            from ..device import BleDevice
            self.device = BleDevice(addr, self.setup.devices.currentText())
        self.device.start()
        self.setup.connect_btn.setText("切断")
        self.update_controls()

    # -- protocol --------------------------------------------------------------
    def load_protocol(self, path: str | None) -> None:
        if not path:
            return
        try:
            p = P.load(path)
        except P.ProtocolError as e:
            QMessageBox.warning(self, "プロトコルを読めません", str(e))
            return
        self.set_protocol(p)
        self.settings.setValue("protocol", path)

    def set_protocol(self, p: P.Protocol) -> None:
        self.protocol = p
        if isinstance(self.device, SimulatedDevice):
            self.device.condition_ids = [c.id for c in p.conditions]
        if p.source and self.setup.proto_combo.findData(p.source) < 0:
            self.setup.proto_combo.blockSignals(True)
            self.setup.proto_combo.addItem(p.name, p.source)
            self.setup.proto_combo.setCurrentIndex(self.setup.proto_combo.count() - 1)
            self.setup.proto_combo.blockSignals(False)
        self.setup.diagram.set_protocol(p)
        i = self.setup.model.findData(p.analysis.artifact_model)  # the protocol says which network to use
        self.setup.model.blockSignals(True)
        self.setup.model.setCurrentIndex(max(0, i))
        self.setup.model.blockSignals(False)
        self.setup.live.set_model(p.analysis.artifact_model)
        lines = [f"<b>{p.name}</b>" + (f"　<span style='color:{theme.MUTED}'>{p.description}</span>" if p.description else "")]
        if not self.setup.diagram.isVisibleTo(self.setup):  # too many phases for the diagram: say it in words
            lines.append("1試行: " + " → ".join(f"{ph.label} {ph.duration:g}秒" for ph in p.phases))
            lines.append(f"条件: {'、'.join(c.label for c in p.conditions)}（各 {p.repetitions} 回、{P.ORDERS[p.order]}）・"
                         f"計 {p.n_trials} 試行")
        if p.after_trial.ratings:
            lines.append("試行後の評価: " + "、".join(r.question for r in p.after_trial.ratings))
        media = sorted({f.name for _c, _ph, f in p.media_files()})
        if media:
            lines.append("提示するメディア: " + "、".join(media))
        lines.append(f"<span style='color:{theme.MUTED}'>{p.source or '（未保存）'}</span>")
        self.setup.proto_summary.setText("<br>".join(lines))
        self.update_controls()

    def open_protocol_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "プロトコルを開く", "", "YAML (*.yaml *.yml)")
        if path:
            self.load_protocol(path)

    def new_protocol(self) -> None:
        dlg = ProtocolEditor(P.blank_protocol(), self, title="新しいプロトコル")
        if dlg.exec() and dlg.result_protocol:
            self.set_protocol(dlg.result_protocol)
            if dlg.saved_path:
                self.settings.setValue("protocol", dlg.saved_path)

    def edit_protocol(self) -> None:
        if not self.protocol:
            return
        dlg = ProtocolEditor(self.protocol, self)
        if dlg.exec() and dlg.result_protocol:
            self.set_protocol(dlg.result_protocol)
            if dlg.saved_path:
                self.settings.setValue("protocol", dlg.saved_path)

    def model_changed(self, name: str) -> None:
        if self.protocol is not None:
            self.protocol.analysis.artifact_model = name
        self.setup.live.set_model(name)

    # -- booth / demo helpers --------------------------------------------------
    def auto_id_changed(self, on: bool) -> None:
        self.settings.setValue("auto_id", "true" if on else "false")
        self.setup.participant.setReadOnly(on)
        if on:
            self.fill_next_id()

    def fill_next_id(self) -> None:
        """Next free P### in the output folder."""
        out = Path(self.setup.out_dir.text().strip() or default_out_dir())
        used = [int(m.group(1)) for d in (out.iterdir() if out.is_dir() else [])
                if d.is_dir() and (m := re.match(r"P(\d+)_", d.name))]
        self.setup.participant.setText(f"P{max(used, default=0) + 1:03d}")

    def update_group(self) -> None:
        """Re-aggregate all analysed sessions of this protocol in the output folder (background)."""
        protocol = self.results_page.protocol or self.protocol
        out = self.setup.out_dir.text().strip() or default_out_dir()
        if protocol is None:
            return

        def job():
            g = aggregate(out, protocol)
            if g is not None:
                save_group(g, out, protocol)
            return g

        self.results_page.group_info.setText("集計中…")
        self.futures.append(("group", self.pool.submit(job)))

    # -- session ---------------------------------------------------------------
    def start_session(self) -> None:
        p, dev = self.protocol, self.device
        if self.setup.auto_id.isChecked():
            self.fill_next_id()
        who = self.setup.participant.text().strip()
        if not (p and dev and dev.connected):
            QMessageBox.information(self, "開始できません", "「1. 準備」でデバイスに接続し、プロトコルを選んでください。")
            return
        if not who:
            QMessageBox.information(self, "開始できません", "「1. 準備」で参加者 ID を入れてください。")
            self.tabs.setCurrentIndex(0)
            self.setup.participant.setFocus()
            return
        media = p.media_files()
        missing = sorted({os.path.normpath(f) for _c, _ph, f in media if not f.exists()})
        if missing:
            QMessageBox.warning(self, "メディアが見つかりません", "次のファイルがありません:\n" + "\n".join(missing)
                                + "\n\nファイルを置くか、「編集…」→「メディア」タブで選び直してください。")
            return
        order, seed = p.schedule()
        labels = [p.condition(c).label for c in order]
        preview = "、".join(labels[:12]) + (" …" if len(labels) > 12 else "")
        ok = QMessageBox.question(self, "計測を開始", f"{len(order)} 試行・計測だけで約 {len(order) * p.trial_seconds / 60:.0f} 分。\n"
                                  f"順序（シード {seed}）: {preview}\n\n開始しますか？")
        if ok != QMessageBox.Yes:
            return
        out = self.setup.out_dir.text().strip() or default_out_dir()
        self.settings.setValue("out_dir", out)
        rec = Recorder(out, who, p, dev.sample_rate, dev.name, order, seed, note=self.setup.note.text())
        self.engine = SessionEngine(p, order, rec, dev.set_context)
        self.engine.listeners.append(self.on_engine)
        self.chunks, self.pending, self.results, self.finalize = [], [], {}, False
        self.results_page.set_session(p, rec.folder, f"{who} — {p.name}（{rec.folder.name}）")
        if media and not (self.pwin and self.pwin.isVisible()):
            self.toggle_participant_window()  # stimuli are shown on the participant screen
        self.engine.start()
        self.tabs.setCurrentIndex(1)
        self.update_controls()

    def toggle_pause(self) -> None:
        if not self.engine:
            return
        if self.engine.state == PHASE:
            self.engine.pause()
        elif self.engine.state == PAUSED:
            self.engine.resume()
        self.update_controls()

    def skip_phase(self) -> None:
        if self.engine:
            self.engine.skip_phase()

    def next_trial(self) -> None:
        if self.engine and self.engine.state == WAITING:
            self.engine.next_trial()

    def redo_trial(self) -> None:
        if self.engine and self.engine.state in (RATING, WAITING):
            self.results.pop(self.engine.trial.trial, None)
            self.engine.redo_trial()

    def stop_session(self) -> None:
        """Ask how to end: keep what was recorded, or throw the session away."""
        if not self.engine or self.engine.state == DONE:
            return
        box = QMessageBox(self)
        box.setWindowTitle("計測を中止")
        box.setText("計測を中止します。ここまでのデータをどうしますか？")
        save = box.addButton("保存して中止", QMessageBox.AcceptRole)
        discard = box.addButton("破棄して中止", QMessageBox.DestructiveRole)
        box.addButton("計測を続ける", QMessageBox.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            self.end_session(discard=False)
        elif box.clickedButton() is discard:
            folder = self.engine.rec.folder
            if QMessageBox.question(self, "破棄の確認", f"このセッションの記録を削除します。元に戻せません。\n{folder}\n\n"
                                    "削除しますか？") == QMessageBox.Yes:
                self.end_session(discard=True)

    def end_session(self, discard: bool) -> None:
        e = self.engine
        if not e or e.state == DONE:
            return
        self.discarding = discard
        e.stop()
        if discard:
            self.finalize = False
            self.pending.clear()
            self.futures = [f for f in self.futures if f[0] != "trial"]  # running analyses are simply ignored
            self.results = {}
            shutil.rmtree(e.rec.folder, ignore_errors=True)
            self.results_page.clear("計測を破棄しました。")
            self.statusBar().showMessage(f"記録を破棄しました: {e.rec.folder.name}")
            if self.setup.auto_id.isChecked():
                self.fill_next_id()
        self.discarding = False

    def on_engine(self, kind: str, info: dict) -> None:
        e = self.engine
        if kind in ("phase_end", "paused", "done") and self.pwin:
            self.pwin.stop_media()
        if kind == "trial_start":
            self._prepare_media(info["trial"], 0)
        elif kind == "phase_end":
            self._prepare_media(info["trial"], self.protocol.phases.index(info["phase"]) + 1)
        if kind == "phase_start":
            f = self.protocol.media_for(info["phase"], self.protocol.condition(info["trial"].condition))
            if f is not None:
                if not (self.pwin and self.pwin.isVisible()):
                    self.toggle_participant_window()
                e.mark("media_start", f.name)
                self.pwin.play_media(f, info["phase"].media_loop)
            if info.get("beep"):
                self.cue.play()
            self.run_page.clear_ratings()
            if self.pwin:
                self.pwin.clear_ratings()
                self.pwin.set_next_visible(False)
        elif kind == "trial_end":
            t = info["trial"]
            self.pending.append(t.as_dict())
        elif kind == "rating":
            target = self.pwin if (self.pwin and self.pwin.isVisible()) else None
            if target:
                target.show_ratings(info["ratings"])
            else:
                self.run_page.show_ratings(info["ratings"], self.submit_ratings)
        elif kind == "waiting":
            self.run_page.clear_ratings()
            if self.pwin:
                self.pwin.clear_ratings()
                self.pwin.set_next_visible(self.protocol.after_trial.wait == "key")
        elif kind == "done":
            self.finalize = not self.discarding
            self.run_page.clear_ratings()
            if self.pwin:
                self.pwin.clear_ratings()
                self.pwin.set_next_visible(False)
        self.update_controls()
        self._refresh_trial_list()
        self._update_status()  # show the new phase on the participant screen at once, not at the next tick

    def _prepare_media(self, trial, from_phase: int) -> None:
        """Preload the next stimulus of this trial so it starts promptly."""
        if not self.pwin:
            return
        cond = self.protocol.condition(trial.condition)
        for ph in self.protocol.phases[from_phase:]:
            f = self.protocol.media_for(ph, cond)
            if f is not None:
                self.pwin.prepare_media(f)
                return

    def submit_ratings(self, values: dict) -> None:
        if self.engine:
            self.engine.submit_ratings(values)

    # -- participant window ----------------------------------------------------
    def toggle_participant_window(self) -> None:
        if self.pwin and self.pwin.isVisible():
            self.pwin.close()
            self.run_page.b_pwin.setText("参加者画面を開く")
            return
        if not self.pwin:
            self.pwin = ParticipantWindow()
            self.pwin.ratings_submitted.connect(self.submit_ratings)
            self.pwin.next_pressed.connect(self.next_trial)
            self.pwin.media_playing.connect(lambda name: self.engine and self.engine.mark("media_playing", name))
            self.pwin.media_failed.connect(lambda msg: self.statusBar().showMessage(f"メディアを再生できません: {msg}"))
        self.pwin.show_countdown = self.run_page.c_count.isChecked()
        screens = QApplication.screens()
        if len(screens) > 1:
            self.pwin.setGeometry(screens[1].geometry())
        if self.run_page.c_full.isChecked():
            self.pwin.showFullScreen()
        else:
            self.pwin.resize(900, 600)
            self.pwin.show()
        self.run_page.b_pwin.setText("参加者画面を閉じる")
        if self.engine and self.engine.state == RATING:  # move pending ratings to the participant
            self.run_page.clear_ratings()
            self.pwin.show_ratings(self.protocol.after_trial.ratings)

    # -- results ---------------------------------------------------------------
    def open_session(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "記録フォルダを選ぶ", self.setup.out_dir.text())
        if not d:
            return
        if not (Path(d) / "eeg.csv").exists():
            QMessageBox.warning(self, "記録ではありません", "eeg.csv がありません。セッションのフォルダを選んでください。")
            return
        self.statusBar().showMessage(f"解析中… {d}")
        self.futures.append(("session", self.pool.submit(analyze_session, d, True)))

    def _submit_ready_trials(self) -> None:
        if not self.pending or not self.engine:
            return
        n = self.engine.rec.n
        fs = self.engine.fs
        ready = [t for t in self.pending
                 if self.engine.state == DONE or all(e is None or n >= e + PAD_S * fs for _, e in t["phases"].values())]
        if not ready:
            return
        eeg = np.concatenate(self.chunks) if self.chunks else np.empty(0)
        for t in ready:
            self.pending.remove(t)
            self.futures.append(("trial", self.pool.submit(analyze_trial, eeg, fs, t, self.protocol)))

    def _collect(self) -> None:
        for item in list(self.futures):
            kind, fut = item
            if not fut.done():
                continue
            self.futures.remove(item)
            try:
                res = fut.result()
            except Exception as e:  # noqa: BLE001 - show any analysis failure
                self.statusBar().showMessage(f"解析エラー: {e}")
                continue
            if kind == "trial" and res is not None and self.engine and self.engine.rec.folder.exists():
                statuses = {t.trial: t.status for t in self.engine.trials} if self.engine else {}
                if statuses.get(res.trial) != "redo":
                    self.results[res.trial] = res
                self.results_page.set_results(list(self.results.values()))
            elif kind == "final":
                self.statusBar().showMessage(f"結果を保存しました: {res}")
                self.results_page.set_results(list(self.results.values()))
                QMessageBox.information(self, "計測終了", f"記録と結果を保存しました。\n{self.engine.rec.folder}")
                self.tabs.setCurrentIndex(2)
                self.update_group()
                if self.setup.auto_id.isChecked():
                    self.fill_next_id()
            elif kind == "group":
                self.results_page.show_group(res)
            elif kind == "session":
                s, results, _summary = res
                self.results_page.set_session(s.protocol, s.folder, f"{s.meta.get('participant')} — "
                                              f"{s.protocol.name}（{s.folder.name}）")
                self.results_page.set_results(results)
                self.statusBar().showMessage(f"解析しました: {s.folder}/results/")
                self.tabs.setCurrentIndex(2)

    def _finalize_if_ready(self) -> None:
        if not self.finalize or self.pending or self.futures:
            return
        self.finalize = False
        e = self.engine
        statuses = {t.trial: t.status for t in e.trials}
        for r in self.results.values():
            r.status = statuses.get(r.trial, r.status)
        results = list(self.results.values())
        self.futures.append(("final", self.pool.submit(save_results, e.rec.folder, results, self.protocol)))

    # -- loop ------------------------------------------------------------------
    def poll(self) -> None:
        self._tick += 1
        dev = self.device
        if dev is not None:
            x = dev.read()
            if len(x):
                self.setup.live.push(x)
                self.run_page.live.push(x)
                if self.engine and self.engine.state != DONE:
                    self.chunks.append(x)  # before feed: a trial ending inside x is analysed from chunks
                    self.engine.feed(x)
            self.setup.dev_status.setText(dev.status + (f"（{dev.error}）" if dev.error and not dev.connected else ""))
        if self.scan_future and self.scan_future.done():
            try:
                found = self.scan_future.result()
                self.setup.devices.clear()
                for name, addr in found:
                    self.setup.devices.addItem(f"{name}", addr)
                self.setup.dev_status.setText(f"{len(found)} 台見つかりました" if found else
                                              "見つかりません（電源と Bluetooth を確認）")
            except Exception as e:  # noqa: BLE001
                self.setup.dev_status.setText(f"検索できません: {e}")
            self.scan_future = None
            self.setup.scan_btn.setEnabled(True)
        if self._tick % 3 == 0:
            page = getattr(self.tabs.currentWidget(), "page", None)  # the page inside the scroll area
            if page is self.setup:
                self.setup.live.redraw()
            elif page is self.run_page:
                self.run_page.live.redraw()
            self._update_status()
        self._submit_ready_trials()
        self._collect()
        self._finalize_if_ready()

    def _update_status(self) -> None:
        e, rp = self.engine, self.run_page
        if not e:
            return
        t = e.trial
        rp.l_trial.setText(f"{t.trial} / {len(e.trials)}" if t else "—")
        rp.l_cond.setText(t.condition_label if t and e.state != DONE else "—")
        if e.state in (PHASE, PAUSED):
            rp.l_phase.setText(e.phase.label + ("（一時停止中）" if e.state == PAUSED else ""))
            rp.l_remain.setText(f"{e.phase_remaining:4.0f} 秒")
        else:
            rp.l_phase.setText({RATING: "評価", WAITING: "試行間", DONE: "終了"}.get(e.state, "—"))
            rp.l_remain.setText("")
        rp.progress.setValue(int(e.progress * 1000))
        rp.instruction.setText("＋（注視点のみ）" if e.phase and e.phase.fixation else e.instruction)
        if self.pwin and self.pwin.isVisible():
            self.pwin.set_instruction(e.instruction, e.phase_remaining if e.state == PHASE else None,
                                      fixation=bool(e.phase and e.phase.fixation))

    def _refresh_trial_list(self) -> None:
        e, lst = self.engine, self.run_page.trial_list
        if not e:
            return
        lst.clear()
        for t in e.trials:
            it = QListWidgetItem(f"{t.trial:>3}. {t.condition_label}　{STATUS_MARK.get(t.status, t.status)}")
            if t is e.trial and e.state != DONE:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            lst.addItem(it)
        if e.trial:
            lst.scrollToItem(lst.item(min(e.ti, lst.count() - 1)))

    def update_controls(self) -> None:
        e, rp = self.engine, self.run_page
        connected = bool(self.device and self.device.connected)
        running = bool(e and e.state != DONE)
        rp.b_start.setEnabled(not running and connected and self.protocol is not None)
        rp.b_pause.setEnabled(bool(e and e.state in (PHASE, PAUSED)))
        rp.b_pause.setText("再開（フェーズを最初から）" if e and e.state == PAUSED else "一時停止")
        rp.b_skip.setEnabled(bool(e and e.state == PHASE))
        rp.b_next.setEnabled(bool(e and e.state == WAITING))
        rp.b_redo.setEnabled(bool(e and e.state in (RATING, WAITING)))
        rp.b_stop.setEnabled(running)
        self.setup.proto_combo.setEnabled(not running)
        self.setup.model.setEnabled(not running)

    def closeEvent(self, ev) -> None:  # noqa: N802 - Qt API
        if self.engine and self.engine.state != DONE:
            if QMessageBox.question(self, "終了", "計測中です。中止して保存し、終了しますか？") != QMessageBox.Yes:
                ev.ignore()
                return
            self.engine.stop()
        if self.device:
            self.device.stop()
        if self.pwin:
            self.pwin.close()
        self.pool.shutdown(wait=True)
        super().closeEvent(ev)


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("TUNE-experiment")
    theme.apply(app)
    win = MainWindow()
    win.show()
    return app.exec()
