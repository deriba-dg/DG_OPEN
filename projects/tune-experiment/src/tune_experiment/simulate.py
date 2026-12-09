"""Run a protocol end-to-end with the simulated device, faster than real time."""
from __future__ import annotations

from pathlib import Path

from . import protocol as P
from .device.simulated import SimulatedDevice
from .recorder import Recorder
from .session import DONE, RATING, WAITING, SessionEngine


def run_simulated(protocol_path: str | None, out_dir: str | Path, reps: int | None = None, seed: int = 0,
                  participant: str = "SIM", ratings: dict[str, float] | None = None) -> Path:
    p = P.load(protocol_path) if protocol_path else P.load(P.builtin_protocols()[0])
    if reps:
        p.repetitions = reps
    order, used_seed = p.schedule(seed=seed)
    dev = SimulatedDevice(seed=seed, condition_ids=[c.id for c in p.conditions])
    rec = Recorder(out_dir, participant, p, dev.sample_rate, dev.name, order, used_seed, note="simulated")
    eng = SessionEngine(p, order, rec, dev.set_context)
    eng.start()
    chunk = dev.sample_rate // 4
    while eng.state != DONE:
        eng.feed(dev.generate(chunk))
        if eng.state == RATING:
            eng.submit_ratings(ratings or {r.id: 50.0 if r.type == "vas" else (r.points + 1) / 2
                                           for r in p.after_trial.ratings})
        if eng.state == WAITING and p.after_trial.wait == "key":
            eng.next_trial()
    return rec.folder
