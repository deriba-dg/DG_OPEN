"""Participant screen: large instruction on black, optional countdown, ratings,
and video / audio stimuli (QtMultimedia)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, Qt, QUrl, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..media import VIDEO_EXT
from .widgets import RatingWidget


TEXT_STYLE = "font-size: 40px; color: #f2f2f2;"


class VideoView(QWidget):
    """Shows the current video frame, scaled to fit, centred on black."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.image = None
        self.frames = 0

    def set_frame(self, frame) -> None:
        img = frame.toImage()
        if not img.isNull():
            self.image = img
            self.frames += 1
            self.update()

    def clear(self) -> None:
        self.image = None
        self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802 - Qt API
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.black)
        if self.image is not None:
            size = self.image.size().scaled(self.size(), Qt.KeepAspectRatio)
            x, y = (self.width() - size.width()) // 2, (self.height() - size.height()) // 2
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRect(x, y, size.width(), size.height()), self.image)


class ParticipantWindow(QWidget):
    ratings_submitted = Signal(dict)
    next_pressed = Signal()
    media_playing = Signal(str)  # file name, when playback has actually started
    media_failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("TUNE-experiment — 参加者画面")
        self.setStyleSheet("""
            QWidget { background: #000; color: #eee; }
            QRadioButton { spacing: 6px; }
            QRadioButton::indicator { width: 20px; height: 20px; border: 2px solid #9aa; border-radius: 12px;
                                      background: #111; }
            QRadioButton::indicator:checked { background: #4aa3df; border-color: #4aa3df; }
            QSlider::groove:horizontal { height: 6px; background: #444; border-radius: 3px; }
            QSlider::sub-page:horizontal { background: #444; border-radius: 3px; }
            QSlider::handle:horizontal { background: #e8e8e8; width: 24px; margin: -9px 0; border-radius: 12px; }
            QPushButton { background: #222; color: #eee; border: 1px solid #555; border-radius: 8px; padding: 8px 24px; }
        """)
        self.show_countdown = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(60, 60, 60, 60)
        self.player = None
        self.audio = None
        self.video = None
        self._src: Path | None = None
        self._announced = True
        self._lay = lay
        lay.addStretch(2)
        self.text = QLabel("")
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setWordWrap(True)
        self.text.setStyleSheet(TEXT_STYLE)
        self._fixation = False
        lay.addWidget(self.text)
        self.count = QLabel("")
        self.count.setAlignment(Qt.AlignCenter)
        self.count.setStyleSheet("font-size: 26px; color: #888;")
        lay.addWidget(self.count)
        self.rating_box = QVBoxLayout()
        lay.addLayout(self.rating_box)
        row = QHBoxLayout()
        row.addStretch()
        self.next_btn = QPushButton("次へ")
        self.next_btn.setStyleSheet("font-size: 24px; padding: 10px 40px; background: #222; color: #eee;"
                                    "border: 1px solid #555; border-radius: 8px;")
        self.next_btn.clicked.connect(self.next_pressed)
        self.next_btn.hide()
        row.addWidget(self.next_btn)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch(3)
        self.rating = None

    # -- media ---------------------------------------------------------------
    def _ensure_player(self) -> bool:
        if self.player is not None:
            return True
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
        except ImportError as e:
            self.media_failed.emit(f"QtMultimedia が使えません: {e}")
            return False
        self._QMediaPlayer = QMediaPlayer
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        # Frames are painted by VideoView rather than a native video window:
        # that behaves the same on every OS, in full screen and inside layouts.
        self.video = VideoView(self)
        self.video.hide()
        self._lay.insertWidget(0, self.video, 100)
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self.video.set_frame)
        self.player.setVideoSink(self.sink)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(lambda _e, msg: self.media_failed.emit(msg))
        return True

    def _on_state(self, state) -> None:
        if state == self._QMediaPlayer.PlaybackState.PlayingState and not self._announced and self._src:
            self._announced = True
            self.media_playing.emit(self._src.name)

    def prepare_media(self, path: Path) -> None:
        """Load a file ahead of time so play_media() starts with little delay."""
        if self._ensure_player() and self._src != path:
            self._src = path
            self.player.setSource(QUrl.fromLocalFile(str(path)))

    def play_media(self, path: Path, loop: bool = False) -> None:
        if not self._ensure_player():
            return
        self.prepare_media(path)
        self.player.setLoops(self._QMediaPlayer.Loops.Infinite if loop else 1)
        is_video = path.suffix.lower() in VIDEO_EXT
        self.video.clear()
        self.video.setVisible(is_video)
        self.text.setVisible(not is_video)
        self.count.setVisible(not is_video)
        self._lay.setContentsMargins(*((0, 0, 0, 0) if is_video else (60, 60, 60, 60)))
        self._announced = False
        self.player.setPosition(0)
        self.player.play()

    def stop_media(self) -> None:
        if self.player is None:
            return
        self._announced = True
        self.player.stop()
        self.video.hide()
        self._lay.setContentsMargins(60, 60, 60, 60)
        self.text.show()
        self.count.show()

    def set_instruction(self, text: str, remaining: float | None = None, fixation: bool = False) -> None:
        """Instruction text with an optional countdown — or, with fixation=True, only a cross."""
        if fixation != self._fixation:
            self._fixation = fixation
            self.text.setStyleSheet("font-size: 72px; color: #b8b8b8;" if fixation else TEXT_STYLE)
        self.text.setText("+" if fixation else text)
        show = remaining is not None and self.show_countdown and not fixation
        self.count.setText(f"{remaining:.0f}" if show else "")

    def show_ratings(self, ratings) -> None:
        self.clear_ratings()
        self.rating = RatingWidget(ratings, big=True)
        self.rating.setStyleSheet("color: #eee;")
        self.rating.submitted.connect(self.ratings_submitted)
        self.rating_box.addWidget(self.rating, alignment=Qt.AlignCenter)

    def clear_ratings(self) -> None:
        if self.rating is not None:
            self.rating.setParent(None)
            self.rating.deleteLater()
            self.rating = None

    def set_next_visible(self, v: bool) -> None:
        self.next_btn.setVisible(v)

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt API
        if e.key() == Qt.Key_Escape and self.isFullScreen():
            self.showNormal()
        elif e.key() in (Qt.Key_Space, Qt.Key_Return) and self.next_btn.isVisible():
            self.next_pressed.emit()
        else:
            super().keyPressEvent(e)
