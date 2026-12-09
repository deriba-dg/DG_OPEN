"""Session folder on disk. Everything is written as it happens, so a crash or
power cut loses at most the last fraction of a second.

  <out>/<participant>_<YYYYmmdd-HHMMSS>/
    eeg.csv        time,voltage — seconds since the first sample, µV
                   (the same columns as TUNE's own CSV export)
    events.csv     sample,time,trial,condition,phase,event,detail
    trials.csv     one row per trial: condition, status, phase start/end samples, ratings
    protocol.yaml  the protocol exactly as run
    session.json   participant, device, seed, schedule, app version, times
    results/       figures and metrics (written by the analysis)
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
from pathlib import Path

import numpy as np

from . import __version__
from .protocol import Protocol, dump_yaml


def safe_name(s: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", s.strip(), flags=re.UNICODE).strip("_")
    return s or "anon"


class Recorder:
    def __init__(self, out_dir: str | Path, participant: str, protocol: Protocol, fs: int,
                 device_name: str, schedule: list[str], seed: int, note: str = "") -> None:
        self.started = dt.datetime.now()
        stamp = self.started.strftime("%Y%m%d-%H%M%S")
        self.folder = Path(out_dir) / f"{safe_name(participant)}_{stamp}"
        n = 1
        while self.folder.exists():
            n += 1
            self.folder = Path(out_dir) / f"{safe_name(participant)}_{stamp}_{n}"
        self.folder.mkdir(parents=True)
        self.fs = fs
        self.n = 0  # samples written
        self.protocol = protocol
        self.meta = {
            "app": "tune_experiment", "version": __version__,
            "participant": participant, "note": note,
            "protocol_name": protocol.name, "protocol_file": protocol.source,
            "device": device_name, "sample_rate": fs,
            "seed": seed, "schedule": schedule,
            "started": self.started.isoformat(timespec="seconds"), "ended": None,
            "status": "running",
        }
        # the protocol as run; media paths are written out in full, so the copy in the
        # session folder still finds the files (they are relative to the original file)
        d = protocol.to_dict()
        for c, cd in zip(protocol.conditions, d["conditions"]):
            cd["media"] = {ph.id: os.path.normpath(f) for ph in protocol.phases
                           if (f := protocol.media_for(ph, c)) is not None}
        for pd in d["phases"]:
            pd["media"] = ""
        (self.folder / "protocol.yaml").write_text(dump_yaml(d), encoding="utf-8")
        self._save_meta()
        self._eeg = open(self.folder / "eeg.csv", "w", newline="", encoding="utf-8")
        self._eeg.write("time,voltage\n")
        self._ev = open(self.folder / "events.csv", "w", newline="", encoding="utf-8")
        self._evw = csv.writer(self._ev)
        self._evw.writerow(["sample", "time", "trial", "condition", "phase", "event", "detail"])

    def write(self, samples: np.ndarray) -> None:
        if len(samples) == 0:
            return
        t = (self.n + np.arange(len(samples))) / self.fs
        self._eeg.write("".join(f"{a:.6f},{b:.3f}\n" for a, b in zip(t, samples)))
        self._eeg.flush()
        self.n += len(samples)

    def event(self, trial: int | None, condition: str | None, phase: str | None, event: str, detail: str = "") -> None:
        self._evw.writerow([self.n, f"{self.n / self.fs:.3f}", "" if trial is None else trial,
                            condition or "", phase or "", event, detail])
        self._ev.flush()

    def save_trials(self, trials: list[dict]) -> None:
        phase_ids = [p.id for p in self.protocol.phases]
        rating_ids = [r.id for r in self.protocol.after_trial.ratings]
        cols = ["trial", "condition", "condition_label", "status"]
        for pid in phase_ids:
            cols += [f"{pid}_start", f"{pid}_end"]
        cols += rating_ids + ["note"]
        tmp = self.folder / "trials.csv.tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for t in trials:
                row = {k: t.get(k, "") for k in ("trial", "condition", "condition_label", "status", "note")}
                for pid in phase_ids:
                    s, e = t.get("phases", {}).get(pid, (None, None))
                    row[f"{pid}_start"] = "" if s is None else s
                    row[f"{pid}_end"] = "" if e is None else e
                for rid in rating_ids:
                    row[rid] = t.get("ratings", {}).get(rid, "")
                w.writerow(row)
        tmp.replace(self.folder / "trials.csv")

    def _save_meta(self) -> None:
        (self.folder / "session.json").write_text(json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def close(self, status: str) -> None:
        self.meta["ended"] = dt.datetime.now().isoformat(timespec="seconds")
        self.meta["status"] = status
        self.meta["samples"] = self.n
        self._save_meta()
        for f in (self._eeg, self._ev):
            if not f.closed:
                f.close()
