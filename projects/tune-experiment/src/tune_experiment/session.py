"""Experiment engine — independent of the GUI, so it can be scripted and tested.

Time is counted in samples, not wall-clock: a 30 s phase ends exactly after
30 × 500 samples have been recorded, so phase lengths in the data are exact
even when Bluetooth delivers packets in bursts. (If the device stops sending,
the phase simply waits.) Instructions follow the data with the transport delay
(typically ≈ 30–80 ms).

Flow per trial:  phase 1 → phase 2 → … → ratings (optional) → wait (key or s)
Controls:
  pause()/resume()   the interrupted phase starts again from the beginning
  skip_phase()       end the current phase now (marked "skipped")
  redo_trial()       after a trial: mark it "redo" and run the same condition again
  stop()             end the session; an unfinished trial is marked "incomplete"
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .protocol import Protocol
from .recorder import Recorder

# states
READY, PHASE, PAUSED, RATING, WAITING, DONE = "ready", "phase", "paused", "rating", "waiting", "done"


@dataclass
class Trial:
    trial: int  # 1-based, in running order
    condition: str
    condition_label: str
    status: str = "pending"  # pending | running | complete | skipped | redo | incomplete
    phases: dict[str, tuple[int | None, int | None]] = field(default_factory=dict)
    ratings: dict[str, float] = field(default_factory=dict)
    note: str = ""

    def as_dict(self) -> dict:
        return {"trial": self.trial, "condition": self.condition, "condition_label": self.condition_label,
                "status": self.status, "phases": self.phases, "ratings": self.ratings, "note": self.note}


class SessionEngine:
    def __init__(self, protocol: Protocol, schedule: list[str], recorder: Recorder,
                 set_device_context: Callable[[str | None, str | None], None] | None = None) -> None:
        self.p = protocol
        self.rec = recorder
        self.fs = recorder.fs
        self.trials = [Trial(i + 1, c, protocol.condition(c).label) for i, c in enumerate(schedule)]
        self.ti = 0  # index of the current trial
        self.pi = 0  # index of the current phase
        self.state = READY
        self.phase_count = 0  # samples recorded in the current phase
        self.wait_count = 0  # samples recorded while waiting (timed wait)
        self.listeners: list[Callable[[str, dict], None]] = []
        self._ctx = set_device_context or (lambda _p, _c: None)
        self._skipped_in_trial = False

    # -- info ----------------------------------------------------------------
    @property
    def trial(self) -> Trial | None:
        return self.trials[self.ti] if self.ti < len(self.trials) else None

    @property
    def phase(self):
        return self.p.phases[self.pi] if self.state in (PHASE, PAUSED) else None

    @property
    def phase_target(self) -> int:
        return int(round(self.p.phases[self.pi].duration * self.fs))

    @property
    def phase_remaining(self) -> float:
        return max(0.0, (self.phase_target - self.phase_count) / self.fs) if self.phase else 0.0

    @property
    def instruction(self) -> str:
        t = self.trial
        if self.state in (PHASE, PAUSED) and t:
            if self.phase.fixation:
                return "+"
            return self.p.instruction(self.phase, self.p.condition(t.condition))
        if self.state in (RATING, WAITING):
            return self.p.after_trial.message
        if self.state == DONE:
            return "おつかれさまでした。計測は終了です。"
        return ""

    @property
    def progress(self) -> float:
        """0–1 over the whole session, by planned time."""
        total = len(self.trials) * self.p.trial_seconds
        done = sum(self.p.trial_seconds for t in self.trials[: self.ti])
        if self.state in (PHASE, PAUSED):
            done += sum(ph.duration for ph in self.p.phases[: self.pi]) + self.phase_count / self.fs
        elif self.state in (RATING, WAITING):
            done += self.p.trial_seconds
        return min(1.0, done / total) if total else 1.0

    def _emit(self, kind: str, **info) -> None:
        for fn in list(self.listeners):
            fn(kind, info)

    def mark(self, event: str, detail: str = "") -> None:
        """Write an extra event (e.g. a stimulus onset) at the current sample."""
        if self.state == DONE:
            return
        t = self.trial
        ph = self.p.phases[self.pi] if self.state in (PHASE, PAUSED) else None
        self.rec.event(t.trial if t else None, t.condition if t else None, ph.id if ph else None, event, detail)

    # -- data ----------------------------------------------------------------
    def feed(self, samples: np.ndarray) -> None:
        """Record new samples and advance the protocol (call with every chunk)."""
        i, n = 0, len(samples)
        while i < n:
            if self.state == PHASE:
                take = min(self.phase_target - self.phase_count, n - i)
                self.rec.write(samples[i:i + take])
                self.phase_count += take
                i += take
                if self.phase_count >= self.phase_target:
                    self._end_phase("")
            elif self.state == WAITING and self.p.after_trial.wait != "key":
                target = int(round(float(self.p.after_trial.wait) * self.fs))
                take = min(target - self.wait_count, n - i)
                self.rec.write(samples[i:i + take])
                self.wait_count += take
                i += take
                if self.wait_count >= target:
                    self.next_trial()
            elif self.state == DONE:
                break  # the session ended inside this chunk; the file is closed
            else:
                self.rec.write(samples[i:])
                i = n

    # -- flow ----------------------------------------------------------------
    def start(self) -> None:
        if self.state != READY:
            return
        self.rec.event(None, None, None, "session_start")
        self._start_trial()

    def _start_trial(self) -> None:
        t = self.trial
        if t is None:
            self._finish("complete")
            return
        t.status = "running"
        self._skipped_in_trial = False
        self.rec.event(t.trial, t.condition, None, "trial_start")
        self._emit("trial_start", trial=t)
        self.pi = 0
        self._start_phase("")

    def _start_phase(self, detail: str) -> None:
        t, ph = self.trial, self.p.phases[self.pi]
        self.state = PHASE
        self.phase_count = 0
        t.phases[ph.id] = (self.rec.n, None)
        self.rec.event(t.trial, t.condition, ph.id, "phase_start", detail)
        self._ctx(ph.id, t.condition)
        self._emit("phase_start", trial=t, phase=ph, beep=self.p.sounds and ph.beep)

    def _end_phase(self, detail: str) -> None:
        t, ph = self.trial, self.p.phases[self.pi]
        start = t.phases[ph.id][0]
        t.phases[ph.id] = (start, self.rec.n)
        self.rec.event(t.trial, t.condition, ph.id, "phase_end", detail)
        self._emit("phase_end", trial=t, phase=ph)
        if self.pi + 1 < len(self.p.phases):
            self.pi += 1
            self._start_phase("")
        else:
            self._end_trial()

    def _end_trial(self) -> None:
        t = self.trial
        t.status = "skipped" if self._skipped_in_trial else "complete"
        self.rec.event(t.trial, t.condition, None, "trial_end", t.status)
        self.rec.save_trials([x.as_dict() for x in self.trials])
        self._ctx("rest", None)
        self._emit("trial_end", trial=t)
        if self.p.after_trial.ratings:
            self.state = RATING
            self._emit("rating", trial=t, ratings=self.p.after_trial.ratings)
        else:
            self._begin_wait()

    def _begin_wait(self) -> None:
        self.state = WAITING
        self.wait_count = 0
        self._emit("waiting", trial=self.trial, is_last=self.ti + 1 >= len(self.trials))

    def submit_ratings(self, values: dict[str, float]) -> None:
        if self.state != RATING:
            return
        t = self.trial
        t.ratings.update(values)
        self.rec.event(t.trial, t.condition, None, "ratings",
                       ";".join(f"{k}={v:g}" for k, v in values.items()))
        self.rec.save_trials([x.as_dict() for x in self.trials])
        self._begin_wait()

    def next_trial(self) -> None:
        if self.state not in (WAITING, RATING):
            return
        self.ti += 1
        self._start_trial()

    def redo_trial(self) -> None:
        """Mark the trial just finished as 'redo' and run the same condition again next."""
        if self.state not in (WAITING, RATING):
            return
        t = self.trial
        t.status = "redo"
        self.rec.event(t.trial, t.condition, None, "trial_redo")
        again = Trial(0, t.condition, t.condition_label)
        self.trials.insert(self.ti + 1, again)
        for k, x in enumerate(self.trials):
            x.trial = k + 1
        self.rec.save_trials([x.as_dict() for x in self.trials])
        self.next_trial()

    def pause(self) -> None:
        if self.state != PHASE:
            return
        t, ph = self.trial, self.p.phases[self.pi]
        self.state = PAUSED
        self.rec.event(t.trial, t.condition, ph.id, "pause")
        self._ctx("rest", None)
        self._emit("paused", trial=t, phase=ph)

    def resume(self) -> None:
        if self.state != PAUSED:
            return
        self._start_phase("restart")  # the interrupted phase is recorded again from its start

    def skip_phase(self) -> None:
        if self.state != PHASE:
            return
        self._skipped_in_trial = True
        self._end_phase("skipped")

    def stop(self) -> None:
        if self.state == DONE:
            return
        t = self.trial
        if t is not None and self.state in (PHASE, PAUSED):
            ph = self.p.phases[self.pi]
            t.phases[ph.id] = (t.phases[ph.id][0], self.rec.n)
            self.rec.event(t.trial, t.condition, ph.id, "phase_end", "stopped")
            t.status = "incomplete"
        self._finish("stopped")

    def _finish(self, status: str) -> None:
        self.state = DONE
        self.rec.event(None, None, None, "session_end", status)
        self.rec.save_trials([x.as_dict() for x in self.trials])
        self.rec.close(status)
        self._ctx("rest", None)
        self._emit("done", status=status)
