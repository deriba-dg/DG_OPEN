"""GUI smoke tests (offscreen). Skipped when Qt can't start."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    # keep the tests away from the user's saved settings (last protocol, output folder)
    os.environ["TUNE_EXPERIMENT_SETTINGS"] = str(tmp_path_factory.mktemp("settings") / "settings.ini")
    try:
        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception as e:  # pragma: no cover - no display libs
        pytest.skip(f"Qt unavailable: {e}")


def test_protocol_editor_roundtrip(app):
    from tune_experiment import protocol as P
    from tune_experiment.gui.protocol_editor import ProtocolEditor

    p = P.load(P.builtin_protocols()[0])
    ed = ProtocolEditor(p)
    assert P.from_dict(ed.to_dict()).to_dict() == p.to_dict()


def test_participant_ratings(app):
    from tune_experiment import protocol as P
    from tune_experiment.gui.participant import ParticipantWindow

    p = P.load(P.builtin_protocols()[0])
    w = ParticipantWindow()
    got = []
    w.ratings_submitted.connect(got.append)
    w.show_ratings(p.after_trial.ratings)
    w.rating._submit()  # likert unanswered → refused
    assert not got and "未回答" in w.rating.hint.text()
    from PySide6.QtWidgets import QRadioButton
    w.rating.findChildren(QRadioButton)[3].setChecked(True)
    w.rating._submit()
    assert got == [{"liking": 50.0, "intensity": 4.0}]


def test_main_window_runs_a_short_session(app, tmp_path, monkeypatch):
    import time

    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("TUNE_EXPERIMENT_SIM_SPEED", "40")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    from tune_experiment.gui.app import MainWindow

    w = MainWindow()
    p = w.protocol
    p.repetitions = 1
    p.after_trial.ratings = []
    p.after_trial.wait = 0.5
    for ph in p.phases:
        ph.duration = 3
    w.set_protocol(p)
    w.setup.kind_sim.setChecked(True)
    w.setup.participant.setText("T")
    w.setup.out_dir.setText(str(tmp_path))
    w.toggle_device()
    w.start_session()
    t0 = time.time()
    while (w.engine.state != "done" or w.futures or w.pending or w.finalize) and time.time() - t0 < 60:
        app.processEvents()
        time.sleep(0.01)
    assert w.engine.state == "done"
    assert len(w.results) == 3
    assert (w.engine.rec.folder / "results" / "tfr.png").exists()
    w.device.stop()


def test_editor_media_grid(app, tmp_path):
    from tune_experiment import protocol as P
    from tune_experiment.gui.protocol_editor import ProtocolEditor

    p = P.load(P.builtin_protocols()[0])
    ed = ProtocolEditor(p)
    assert ed.media.rowCount() == 3 and ed.media.columnCount() == 3
    ed.media.item(0, 1).setText(str(tmp_path / "A.mp4"))  # condition A × phase during
    q = P.from_dict(ed.to_dict())
    assert q.media_for(q.phase("during"), q.condition("A")) == tmp_path / "A.mp4"
    assert q.media_for(q.phase("during"), q.condition("B")) is None
    assert ProtocolEditor(q).media.item(0, 1).text() == str(tmp_path / "A.mp4")  # survives reopening


def _run_window(app, tmp_path, monkeypatch, durations=(3, 3, 3)):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    from tune_experiment.gui.app import MainWindow

    w = MainWindow()
    p = w.protocol
    p.repetitions = 1
    p.after_trial.ratings = []
    p.after_trial.wait = 0.5
    for ph, d in zip(p.phases, durations):
        ph.duration = d
    w.set_protocol(p)
    w.setup.kind_sim.setChecked(True)
    w.setup.participant.setText("T")
    w.setup.out_dir.setText(str(tmp_path))
    w.run_page.c_full.setChecked(False)
    w.toggle_device()
    return w


def test_stop_and_discard_removes_the_recording(app, tmp_path, monkeypatch):
    import time

    monkeypatch.setenv("TUNE_EXPERIMENT_SIM_SPEED", "20")
    w = _run_window(app, tmp_path, monkeypatch)
    w.start_session()
    folder = w.engine.rec.folder
    t0 = time.time()
    while w.engine.rec.n < 5000 and time.time() - t0 < 30:  # into the second trial
        app.processEvents()
        time.sleep(0.01)
    assert folder.exists()
    w.end_session(discard=True)
    for _ in range(100):
        app.processEvents()
        time.sleep(0.01)
    assert w.engine.state == "done" and not folder.exists() and not w.results and not w.finalize
    assert list(tmp_path.iterdir()) == []
    w.device.stop()


def test_video_frames_reach_the_participant_screen(app, tmp_path, monkeypatch):
    import shutil
    import subprocess
    import time

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available to make a test clip")
    clip = tmp_path / "A.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=4",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    monkeypatch.setenv("TUNE_EXPERIMENT_SIM_SPEED", "1")
    w = _run_window(app, tmp_path / "out", monkeypatch, durations=(1, 3, 1))
    for c in w.protocol.conditions:
        c.media = {"during": str(clip)}
    w.start_session()
    pw = w.pwin
    assert pw is not None and pw.isVisible()  # opened automatically because the protocol has media
    t0 = time.time()
    while time.time() - t0 < 20 and not (pw.video and pw.video.frames > 5):
        app.processEvents()
        time.sleep(0.01)
    if pw.video is None or pw.video.frames == 0:
        w.end_session(discard=True)
        w.device.stop()
        pytest.skip("no video backend in this environment")
    assert pw.video.isVisible() and not pw.text.isVisible()
    img = pw.grab().toImage()
    assert img.pixelColor(img.width() // 2, img.height() // 2).lightness() > 0  # a frame is painted, not black
    w.end_session(discard=True)
    assert not pw.video.isVisible() and pw.text.isVisible()
    w.device.stop()


def test_auto_id_and_group_tab(app, tmp_path, monkeypatch):
    import time

    monkeypatch.setenv("TUNE_EXPERIMENT_SIM_SPEED", "40")
    w = _run_window(app, tmp_path, monkeypatch, durations=(3, 3, 3))
    w.setup.auto_id.setChecked(True)
    assert w.setup.participant.text() == "P001"
    for expected in ("P001", "P002"):
        w.start_session()
        assert w.engine.rec.folder.name.startswith(expected + "_")
        t0 = time.time()
        while (w.engine.state != "done" or w.futures or w.pending or w.finalize) and time.time() - t0 < 60:
            app.processEvents()
            time.sleep(0.01)
    g = w.results_page.group
    assert g is not None and len(g.sessions) == 2
    assert w.setup.participant.text() == "P003"
    assert (tmp_path / "_group_食品A_B_なしの比較_各10回" / "group.png").exists()
    w.setup.auto_id.setChecked(False)
    w.device.stop()


def test_autoscale_grows_at_once_and_shrinks_after_a_hold():
    from tune_experiment.gui.widgets import AutoScale, nice_ceil

    assert [nice_ceil(v) for v in (0.9, 12, 100, 101, 740, 760)] == [1.0, 15.0, 100.0, 150.0, 750.0, 1000.0]
    sc = AutoScale(nice_ceil, hold=1.0, minimum=10.0)
    assert sc.update(80, 0.0) == 100.0
    sc.update(9000, 0.1)
    assert sc.goal == 10000.0  # a big deflection: more room immediately
    for k in range(5):
        sc.update(9000, 0.2 + 0.1 * k)
    assert sc.shown == 10000.0  # and the axis gets there within a few frames
    t = 1.0
    sc.update(80, t)
    assert sc.goal == 10000.0  # small again, but not for long enough yet
    sc.update(80, t + 0.5)
    sc.update(5000, t + 0.6)  # something bigger in between
    sc.update(80, t + 0.7)
    sc.update(80, t + 1.5)
    assert sc.goal == 5000.0  # down to the largest step needed in the last second, not further
    sc.update(80, t + 1.8)
    assert sc.goal == 100.0  # already on the way down: the next step follows quickly
    for k in range(8):
        sc.update(80, t + 1.9 + 0.1 * k)
    assert sc.shown == 100.0
    # on the way down (another shrink within 2 s) each further step waits only 0.25 s
    sc.update(40, t + 2.8)
    sc.update(40, t + 3.1)
    assert sc.goal == 50.0
    assert sc.update(3, 20.0) == 50.0
    sc.update(3, 21.1)
    assert 10.0 < sc.update(3, 21.3) < 50.0  # gliding
    assert sc.update(3, 21.6) == 10.0  # never below the minimum


def test_window_fits_a_small_screen(app):
    from tune_experiment.gui.app import MainWindow

    w = MainWindow()
    w.show()
    app.processEvents()
    assert w.minimumSizeHint().height() < 600  # pages scroll instead of forcing a tall window
    w.resize(1100, 640)
    app.processEvents()
    assert w.height() == 640
    w.close()
