"""Reading a session folder back (for analysis, the results viewer, or your own scripts).

    from tune_experiment.io import load_session
    s = load_session("data/P01_20261201-101500")
    s.eeg            # µV, numpy array
    s.fs             # 500
    s.trials         # list of dicts: condition, status, phases={pid: (start, end)}, ratings
    raw = s.to_mne() # mne.io.RawArray with one annotation per phase (needs `pip install mne`)
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import protocol as P


@dataclass
class SessionData:
    folder: Path
    eeg: np.ndarray
    fs: int
    protocol: P.Protocol
    trials: list[dict]
    meta: dict
    events: list[dict]

    def to_mne(self):
        import mne  # optional dependency

        info = mne.create_info(["TUNE"], self.fs, ch_types="eeg")
        raw = mne.io.RawArray(self.eeg[None, :] * 1e-6, info, verbose=False)
        on, dur, desc = [], [], []
        for t in self.trials:
            for pid, (s, e) in t["phases"].items():
                if s is None or e is None:
                    continue
                on.append(s / self.fs)
                dur.append((e - s) / self.fs)
                desc.append(f"{t['condition']}/{pid}/{t['status']}")
        raw.set_annotations(mne.Annotations(on, dur, desc))
        return raw


def read_eeg(path: Path) -> np.ndarray:
    data = np.loadtxt(path, delimiter=",", skiprows=1, usecols=1, ndmin=1)
    return np.asarray(data, dtype=np.float64)


def read_trials(path: Path, protocol: P.Protocol) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            phases = {}
            for ph in protocol.phases:
                s, e = row.get(f"{ph.id}_start", ""), row.get(f"{ph.id}_end", "")
                if s != "":
                    phases[ph.id] = (int(s), int(e) if e != "" else None)
            ratings = {}
            for r in protocol.after_trial.ratings:
                v = row.get(r.id, "")
                if v != "":
                    ratings[r.id] = float(v)
            out.append({"trial": int(row["trial"]), "condition": row["condition"],
                        "condition_label": row.get("condition_label", row["condition"]),
                        "status": row["status"], "phases": phases, "ratings": ratings,
                        "note": row.get("note", "")})
    return out


def load_session(folder: str | Path) -> SessionData:
    folder = Path(folder)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    protocol = P.load(folder / "protocol.yaml")
    eeg = read_eeg(folder / "eeg.csv")
    with open(folder / "events.csv", encoding="utf-8") as f:
        events = list(csv.DictReader(f))
    return SessionData(folder, eeg, int(meta.get("sample_rate", 500)), protocol,
                       read_trials(folder / "trials.csv", protocol), meta, events)
