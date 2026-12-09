"""Block diagram of a protocol for the setup screen: one trial as a row of
blocks (width ∝ duration), then what follows the trial, and a line with the
conditions and how often / in what order they run."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import protocol as P
from ..colors import ACCENT, BORDER, CONDITIONS, INK, MUTED, SURFACE

MAX_PHASES = 10  # more than this: too dense to be useful, the diagram is hidden
BLOCK_H, GAP, MIN_W, EXTRA_W = 46, 6, 64, 70
ORDER_SHORT = {"block_random": "ブロックごとにランダム", "random": "完全ランダム", "fixed": "固定順で交互",
               "sequential": "条件ごとにまとめて"}


class ProtocolDiagram(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.p: P.Protocol | None = None
        self.setFixedHeight(18 + BLOCK_H + 34)

    def set_protocol(self, p: P.Protocol | None) -> None:
        self.p = p
        self.setVisible(p is not None and len(p.phases) <= MAX_PHASES)
        self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802 - Qt API
        p = self.p
        if p is None:
            return
        g = QPainter(self)
        g.setRenderHint(QPainter.Antialiasing)
        small = QFont(self.font())
        small.setPointSizeF(max(8.0, self.font().pointSizeF() - 2))
        bold = QFont(self.font())
        bold.setBold(True)
        fm, fms = QFontMetrics(self.font()), QFontMetrics(small)

        # blocks after the trial: ratings, then the wait before the next trial
        extras = []
        if p.after_trial.ratings:
            extras.append(("評価", f"{len(p.after_trial.ratings)} 項目"))
        extras.append(("次へ", "キー待ち") if p.after_trial.wait == "key" else ("休止", f"{float(p.after_trial.wait):g} 秒"))

        W = self.width() - 2
        n = len(p.phases)
        free = W - len(extras) * (EXTRA_W + GAP) - (n - 1) * GAP - n * MIN_W
        total = sum(ph.duration for ph in p.phases) or 1.0
        widths = [MIN_W + max(0.0, free) * ph.duration / total for ph in p.phases]

        g.setFont(small)
        g.setPen(QColor(MUTED))
        g.drawText(QRectF(1, 0, W, 16), Qt.AlignLeft | Qt.AlignVCenter, f"1 試行（{p.trial_seconds:g} 秒）")

        def block(x: float, w: float, title: str, sub: str, fill: str | None, ink: str, dashed: bool = False) -> None:
            r = QRectF(x, 18, w, BLOCK_H)
            pen = QPen(QColor(BORDER if fill != ACCENT else ACCENT), 1)
            if dashed:
                pen.setStyle(Qt.DashLine)
            g.setPen(pen)
            g.setBrush(QColor(fill) if fill else Qt.NoBrush)
            g.drawRoundedRect(r, 6, 6)
            g.setPen(QColor(ink))
            g.setFont(bold)
            g.drawText(QRectF(x + 4, 18 + 5, w - 8, 18), Qt.AlignCenter, fm.elidedText(title, Qt.ElideRight, int(w - 8)))
            g.setFont(small)
            g.setPen(QColor(ink if fill == ACCENT else MUTED))
            g.drawText(QRectF(x + 4, 18 + 24, w - 8, 16), Qt.AlignCenter, fms.elidedText(sub, Qt.ElideRight, int(w - 8)))

        x = 1.0
        has_media = {ph.id for _c, ph, _f in p.media_files()}
        for ph, w in zip(p.phases, widths):
            media = ph.id in has_media
            base = ph.id == p.baseline_phase
            block(x, w, ("▶ " if media else "") + ph.label, f"{ph.duration:g} 秒" + ("・基準" if base else ""),
                  ACCENT if media else ("#eef1f5" if base else SURFACE), "#ffffff" if media else INK)
            for t, _lab in ph.markers:  # e.g. the event in a video
                mx = x + w * t / ph.duration
                g.setPen(QPen(QColor("#ffffff" if media else INK), 1.4, Qt.DotLine))
                g.drawLine(int(mx), 18 + 3, int(mx), 18 + BLOCK_H - 3)
            x += w + GAP
        for title, sub in extras:
            block(x, EXTRA_W, title, sub, None, MUTED, dashed=True)
            x += EXTRA_W + GAP

        # conditions and repetition
        y = 18 + BLOCK_H + 10
        g.setFont(self.font())
        cx = 1.0
        for i, c in enumerate(p.conditions):
            label = c.label
            tw = fm.horizontalAdvance(label)
            if cx + 16 + tw > W * 0.62 and i < len(p.conditions) - 1:
                g.setPen(QColor(MUTED))
                g.drawText(QRectF(cx, y, 80, 18), Qt.AlignLeft | Qt.AlignVCenter, f"… ほか {len(p.conditions) - i}")
                cx += 80
                break
            g.setPen(Qt.NoPen)
            g.setBrush(QColor(CONDITIONS[i % len(CONDITIONS)]))
            g.drawEllipse(QRectF(cx, y + 5, 8, 8))
            g.setPen(QColor(INK))
            g.drawText(QRectF(cx + 13, y, tw + 4, 18), Qt.AlignLeft | Qt.AlignVCenter, label)
            cx += 13 + tw + 18
        mins = p.n_trials * p.trial_seconds / 60
        dur = f"約 {mins:.0f} 分" if mins >= 1.5 else f"約 {p.n_trials * p.trial_seconds:.0f} 秒"
        g.setPen(QColor(MUTED))
        g.drawText(QRectF(cx, y, W - cx, 18), Qt.AlignRight | Qt.AlignVCenter,
                   f"× 各 {p.repetitions} 回　{ORDER_SHORT.get(p.order, p.order)}　計 {p.n_trials} 試行・計測 {dur}")
        g.end()
