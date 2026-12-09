"""Results: condition averages (or one trial), updated after every trial."""
from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import plots
from ..analysis import curve_bands, metrics_rows, summaries


class FigureTab(QWidget):
    def __init__(self, draw) -> None:
        super().__init__()
        self.draw_fn = draw
        self.fig = Figure(figsize=(9, 5), dpi=100)  # fixed: a user matplotlibrc may set another default
        self.canvas = FigureCanvasQTAgg(self.fig)
        lay = QVBoxLayout(self)
        lay.addWidget(self.canvas)
        self.pending = None  # data waiting to be drawn when the tab is looked at

    def show_summary(self, s) -> None:
        """Draw now if the tab is on screen, else when it is next shown (drawing every
        tab after every trial would stall the measurement screen)."""
        self.pending = s
        if self.isVisible():
            self.draw_pending()

    def draw_pending(self) -> None:
        if self.pending is not None and self.draw_fn is not None:
            s, self.pending = self.pending, None
            self.draw_fn(s, self.fig)
            self.canvas.draw_idle()

    def showEvent(self, ev) -> None:  # noqa: N802 - Qt API
        super().showEvent(ev)
        self.draw_pending()


class ResultsPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.protocol = None
        self.results = []
        self.folder: Path | None = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.title = QLabel("まだ結果はありません。計測すると試行ごとにここが更新されます。")
        self.title.setProperty("role", "value")
        top.addWidget(self.title, 1)
        top.addWidget(QLabel("表示"))
        self.view = QComboBox()
        self.view.addItem("条件ごとの平均", None)
        self.view.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.view)
        self.open_btn = QPushButton("保存フォルダを開く")
        self.open_btn.clicked.connect(self.open_folder)
        self.open_btn.setEnabled(False)
        top.addWidget(self.open_btn)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        self.tfr = FigureTab(plots.tfr_figure)
        self.band_tabs: dict[str, FigureTab] = {}  # one time-course tab per band (see _set_bands)
        self.pm = FigureTab(plots.phase_means_figure)
        self.table = QTableWidget()
        self.tabs.addTab(self.tfr, "時間周波数")
        self.tabs.addTab(self.pm, "フェーズ平均・評価")
        self.tabs.addTab(self.table, "試行ごとの数値")
        # accumulated over participants (same protocol, same output folder) — see group.py
        self.group_tab = QWidget()
        gl = QVBoxLayout(self.group_tab)
        grow = QHBoxLayout()
        self.group_info = QLabel("同じ保存先・同じプロトコルの記録を、参加者をまたいで集計します。")
        self.group_info.setProperty("role", "muted")
        self.group_info.setWordWrap(True)
        self.group_btn = QPushButton("蓄積を更新")
        self.group_view = QComboBox()
        self.group_view.addItem("瞬きと帯域パワー", None)
        self.group_view.addItem("時間周波数", "tfr")
        self.group_view.currentIndexChanged.connect(self._draw_group)
        grow.addWidget(self.group_info, 1)
        grow.addWidget(self.group_view)
        grow.addWidget(self.group_btn)
        gl.addLayout(grow)
        self.group_fig = FigureTab(self._paint_group)  # drawn only while this tab is on screen
        gl.addWidget(self.group_fig, 1)
        self.group = None
        self.group_index = self.tabs.addTab(self.group_tab, "蓄積（全参加者）")
        lay.addWidget(self.tabs, 1)
        self.note = QLabel("")
        self.note.setProperty("role", "muted")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)

    def set_session(self, protocol, folder: Path | None, title: str) -> None:
        self.protocol = protocol
        self.folder = folder
        self.results = []
        self.title.setText(title)
        self.open_btn.setEnabled(folder is not None)
        self._set_bands(list(curve_bands(protocol)))
        self._fill_view_choices()

    def _set_bands(self, bands: list[str]) -> None:
        """One 'power over time' tab per band, the focus band first, after the time–frequency tab."""
        if list(self.band_tabs) == bands:
            return
        for tab in self.band_tabs.values():
            self.tabs.removeTab(self.tabs.indexOf(tab))
            tab.deleteLater()
        self.band_tabs = {}
        for i, b in enumerate(bands):
            tab = FigureTab(lambda pairs, fig, b=b: plots.timecourse_figure(pairs, fig, band=b))
            self.band_tabs[b] = tab
            self.tabs.insertTab(1 + i, tab, f"{plots.band_name(b)} 推移")
        self.group_index = self.tabs.indexOf(self.group_tab)

    def clear(self, message: str) -> None:
        self.results, self.folder = [], None
        self.title.setText(message)
        self.note.setText("")
        self.open_btn.setEnabled(False)
        self._fill_view_choices()
        for tab in (self.tfr, *self.band_tabs.values(), self.pm):
            tab.pending = None
            tab.fig.clear()
            tab.canvas.draw_idle()
        self.table.setRowCount(0)

    def show_group(self, g, message: str = "") -> None:
        self.group = g
        if g is None:
            self.group_info.setText(message or "この保存先には、このプロトコルの解析済みの記録がまだありません。")
            self.group_fig.pending = None
            self.group_fig.fig.clear()
            self.group_fig.canvas.draw_idle()
            return
        n_trials = sum(len(v) for v in g.blinks.values())
        text = f"参加者 {len(g.sessions)} 人・{n_trials} 試行を集計（{g.protocol_name}）。"
        if g.skipped:
            text += f" 使えなかった記録 {len(g.skipped)} 件: " + " / ".join(g.skipped[:3])
        self.group_info.setText(text)
        # one entry per band, then the time–frequency map
        want = [(f"瞬きと {plots.band_name(b)}", b) for b in g.summary.band_mean] + [("時間周波数", "tfr")]
        if [self.group_view.itemData(i) for i in range(self.group_view.count())] != [d for _t, d in want]:
            self.group_view.blockSignals(True)
            self.group_view.clear()
            for text_, data in want:
                self.group_view.addItem(text_, data)
            self.group_view.blockSignals(False)
        self._draw_group()

    def _draw_group(self) -> None:
        if self.group is not None:
            self.group_fig.show_summary(self.group)

    def _paint_group(self, g, fig) -> None:
        view = self.group_view.currentData()
        if view == "tfr":
            plots.tfr_figure([("参加者平均", g.summary)], fig)
        else:
            plots.group_figure(g, fig, band=view)

    def set_results(self, results) -> None:
        self.results = sorted(results, key=lambda r: r.trial)
        self._fill_view_choices()
        self.refresh()

    def _fill_view_choices(self) -> None:
        cur = self.view.currentData()
        self.view.blockSignals(True)
        self.view.clear()
        self.view.addItem("条件ごとの平均", None)
        for r in self.results:
            self.view.addItem(f"試行 {r.trial}: {r.label}（{r.status}）", r.trial)
        i = self.view.findData(cur)
        self.view.setCurrentIndex(max(0, i))
        self.view.blockSignals(False)

    def refresh(self) -> None:
        if not self.protocol or not self.results:
            return
        pick = self.view.currentData()
        if pick is None:
            pairs = summaries(self.results, self.protocol)
            s = pairs[0][1]
            total = sum(s.n_trials.values())
            self.note.setText(f"平均に使った試行: {total}（" + "、".join(
                f"{lab} {s.n_trials[c]}" for c, lab in s.conditions) + "）。"
                f"dB は各試行の「{self.protocol.phase(self.protocol.baseline_phase).label}」の平均に対する変化。"
                "やり直した試行（redo）は除いています。"
                + ("除去あり／なしを、時間の図では上下に、フェーズ平均では左右に並べています。" if len(pairs) > 1 else ""))
        else:
            r = next(x for x in self.results if x.trial == pick)
            only = dataclasses.replace(self.protocol, conditions=[self.protocol.condition(r.condition)])
            pairs = summaries([dataclasses.replace(r, status="complete")], only)
            ph = "、".join(f"{self.protocol.phase(k).label}: 除外 {v.rejected * 100:.0f}% / 瞬き {v.blinks}"
                          for k, v in r.phases.items())
            self.note.setText(f"試行 {r.trial}（{r.label}）— {ph}")
        for tab in (self.tfr, *self.band_tabs.values(), self.pm):
            tab.show_summary(pairs)
        self._fill_table()

    def _fill_table(self) -> None:
        rows = metrics_rows(self.results, self.protocol)
        cols = list(dict.fromkeys(k for r in rows for k in r))
        self.table.setColumnCount(len(cols))
        self.table.setRowCount(len(rows))
        self.table.setHorizontalHeaderLabels(cols)
        for i, r in enumerate(rows):
            for j, c in enumerate(cols):
                v = r.get(c, "")
                self.table.setItem(i, j, QTableWidgetItem(f"{v:.3g}" if isinstance(v, float) else str(v)))
        self.table.resizeColumnsToContents()

    def open_folder(self) -> None:
        if not self.folder:
            return
        path = str(self.folder)
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
