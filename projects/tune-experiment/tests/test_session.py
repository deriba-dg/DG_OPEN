import csv

import numpy as np

from tune_experiment import protocol as P
from tune_experiment.device.simulated import SimulatedDevice
from tune_experiment.io import load_session
from tune_experiment.recorder import Recorder
from tune_experiment.session import DONE, PAUSED, PHASE, RATING, WAITING, SessionEngine


def make(tmp_path, reps=1):
    p = P.load(P.builtin_protocols()[0])
    p.repetitions = reps
    for ph in p.phases:
        ph.duration = 2.0
    order, seed = p.schedule(seed=1)
    dev = SimulatedDevice(seed=0, condition_ids=[c.id for c in p.conditions])
    rec = Recorder(tmp_path, "T01", p, 500, dev.name, order, seed)
    return p, dev, rec, SessionEngine(p, order, rec, dev.set_context)


def drive(eng, dev, until=None, chunk=37):
    while eng.state != DONE:
        eng.feed(dev.generate(chunk))
        if until and until():
            return
        if eng.state == RATING:
            eng.submit_ratings({"liking": 70, "intensity": 5})
        if eng.state == WAITING:
            eng.next_trial()


def test_phase_lengths_are_exact_in_samples(tmp_path):
    p, dev, rec, eng = make(tmp_path)
    eng.start()
    drive(eng, dev)
    s = load_session(rec.folder)
    assert len(s.trials) == 3 and all(t["status"] == "complete" for t in s.trials)
    for t in s.trials:
        for pid, (a, b) in t["phases"].items():
            assert b - a == 1000
        assert t["ratings"] == {"liking": 70.0, "intensity": 5.0}
    assert len(s.eeg) == rec.n >= 3 * 3000
    assert s.meta["status"] == "complete" and s.meta["seed"] == 1


def test_pause_restarts_phase(tmp_path):
    p, dev, rec, eng = make(tmp_path)
    eng.start()
    eng.feed(dev.generate(600))  # 1.2 s into the first phase
    eng.pause()
    assert eng.state == PAUSED
    eng.feed(dev.generate(400))  # recorded, but not counted
    eng.resume()
    assert eng.state == PHASE and eng.phase_count == 0
    start_after_resume = rec.n
    drive(eng, dev)
    s = load_session(rec.folder)
    a, b = s.trials[0]["phases"]["pre"]
    assert a == start_after_resume and b - a == 1000
    kinds = [e["event"] for e in s.events]
    assert "pause" in kinds and any(e["detail"] == "restart" for e in s.events)


def test_skip_redo_and_stop(tmp_path):
    p, dev, rec, eng = make(tmp_path, reps=2)
    eng.start()
    eng.feed(dev.generate(100))
    eng.skip_phase()  # pre ends early
    drive(eng, dev, until=lambda: eng.state in (RATING, WAITING))
    if eng.state == RATING:
        eng.submit_ratings({"liking": 10})
    first_cond = eng.trial.condition
    eng.redo_trial()  # same condition again, next
    assert eng.trial.condition == first_cond and eng.trials[0].status == "redo"
    eng.feed(dev.generate(300))
    eng.stop()
    assert eng.state == DONE
    with open(rec.folder / "trials.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["status"] == "redo" and rows[1]["status"] == "incomplete"
    assert len(rows) == 7  # 6 planned + 1 redo


def test_eeg_csv_matches_tune_format(tmp_path):
    p, dev, rec, eng = make(tmp_path)
    eng.start()
    drive(eng, dev)
    with open(rec.folder / "eeg.csv", encoding="utf-8") as f:
        assert f.readline().strip() == "time,voltage"
        t1 = float(f.readline().split(",")[0])
        t2 = float(f.readline().split(",")[0])
    assert np.isclose(t2 - t1, 1 / 500)


def test_session_can_end_in_the_middle_of_a_chunk(tmp_path):
    p, dev, rec, eng = make(tmp_path)
    p.after_trial.ratings = []
    p.after_trial.wait = 0.5  # timed wait: the last trial ends the session from inside feed()
    eng.start()
    while eng.state != DONE:
        eng.feed(dev.generate(800))
    assert rec.meta["status"] == "complete" and rec.n == 3 * (3000 + 250)
