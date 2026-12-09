"""Per-trial and per-condition analysis.

For every trial (on a span covering its phases plus 2 s either side):
  1. blink removal (TUNE's network) and blink count per phase
  2. 50/60 Hz notches, 0.5 Hz high-pass, down-sampling to 250 Hz
  3. Morlet power, 1-Hz steps (n_cycles = max(3, f/2)), averaged into 0.25-s bins
  4. movement rejection: bins whose broadband power exceeds
     median + k·1.4826·MAD of the baseline phase (and ≥ 4 × its median),
     ± 0.5 s, are set to NaN (k = analysis.reject_k; 0 turns it off)
  5. per phase: band powers (µV², mean over kept bins) and their change from
     the baseline phase in dB

With analysis.blink_removal on, steps 2–5 are also run on the signal without
blink removal, and every figure and table shows the two versions side by side.

Per condition (trials with status complete / skipped / incomplete; "redo" excluded):
  * time–frequency map: P / (baseline-phase mean per frequency) per trial,
    averaged over trials, then 10·log10 (averaging ratios, not dB, keeps the
    baseline at 0 dB); phases laid end to end on their planned durations
  * focus-band (e.g. α) time course: per-trial ratio to the baseline mean,
    1-s smoothing, in dB; mean ± SEM over trials
  * table of phase means
"""
from __future__ import annotations

import csv
import json
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .processing.blink import blink_artifact, detect_blinks
from .processing.tfr import bin_mean, condition_signal, downsample, morlet_power
from .protocol import Protocol

PAD_S = 2.0
BIN_S = 0.25
USE_STATUS = ("complete", "skipped", "incomplete")


@dataclass
class PhaseResult:
    id: str
    duration: float  # actual seconds
    tfr: np.ndarray  # (F, T) µV², NaN where rejected
    band_power: dict[str, float]
    band_db: dict[str, float]  # vs baseline phase of the same trial
    blinks: int
    rejected: float  # fraction of bins rejected


@dataclass
class TrialResult:
    trial: int
    condition: str
    label: str
    status: str
    phases: dict[str, PhaseResult]
    ratings: dict[str, float] = field(default_factory=dict)
    phases_raw: dict[str, PhaseResult] | None = None  # same analysis without blink removal
    # blink times (s) on the trial's planned timeline (phases end to end); None = blinks not detected
    blink_times: np.ndarray | None = None


@dataclass
class Summary:
    freqs: np.ndarray
    bin_s: float
    phase_ids: list[str]
    phase_labels: list[str]
    phase_bins: list[int]  # planned bins per phase
    conditions: list[tuple[str, str]]  # (id, label)
    focus_band: str
    tfr_db: dict[str, np.ndarray]  # cond -> (F, T_total)
    focus_mean: dict[str, np.ndarray]  # cond -> (T_total,)
    focus_sem: dict[str, np.ndarray]
    # the same time course for every band shown (focus band first): band -> cond -> (T_total,)
    band_mean: dict[str, dict[str, np.ndarray]] = field(default_factory=dict, kw_only=True)
    band_sem: dict[str, dict[str, np.ndarray]] = field(default_factory=dict, kw_only=True)
    n_trials: dict[str, int]
    phase_db: dict[str, dict[str, list[float]]]  # cond -> phase -> per-trial focus-band dB
    ratings: dict[str, dict[str, list[float]]]  # cond -> rating id -> values
    baseline: str = ""  # phase id the dB values are relative to
    rating_labels: dict[str, str] = field(default_factory=dict)  # rating id -> question
    markers: list[tuple[float, str]] = field(default_factory=list)  # (s from trial start, label)
    # cond -> blink times of each trial used (s on the planned timeline); empty if blinks weren't detected
    blinks: dict[str, list[np.ndarray]] = field(default_factory=dict)
    # cond -> [(t0, t1, image)]: stills of the stimulus video (see media.py); filled by summaries()
    strips: dict[str, list] = field(default_factory=dict)

    @property
    def times(self) -> np.ndarray:
        return (np.arange(sum(self.phase_bins)) + 0.5) * self.bin_s

    @property
    def boundaries(self) -> list[float]:
        return list(np.cumsum(self.phase_bins) * self.bin_s)


STANDARD_BANDS = {"delta": (1.0, 4.0), "theta": (4.0, 8.0), "alpha": (8.0, 13.0), "beta": (13.0, 30.0)}


def curve_bands(protocol: Protocol) -> dict[str, tuple[float, float]]:
    """Bands whose time course is shown: the focus band first, then δ, θ, α, β and any
    other band of the protocol. The standard four are included even if the protocol
    doesn't list them, as long as the analysed frequency range covers them."""
    an = protocol.analysis
    bands = {an.focus_band: tuple(an.bands[an.focus_band])}
    for name, rng in STANDARD_BANDS.items():
        bands.setdefault(name, tuple(an.bands.get(name, rng)))
    for name, rng in an.bands.items():
        bands.setdefault(name, tuple(rng))
    return {k: (lo, hi) for k, (lo, hi) in bands.items()
            if k == an.focus_band or (hi > an.freq_min and lo < an.freq_max)}


def freqs_for(protocol: Protocol) -> np.ndarray:
    a = protocol.analysis
    return np.arange(a.freq_min, a.freq_max + 1e-9, 1.0)


def analyze_trial(eeg: np.ndarray, fs: float, trial: dict, protocol: Protocol) -> TrialResult | None:
    """Analyse one trial. With analysis.blink_removal on, the trial is analysed
    twice — after blink removal (`phases`) and without it (`phases_raw`) — so the
    two can be compared side by side; otherwise only once (`phases`)."""
    an = protocol.analysis
    spans = {pid: se for pid, se in trial["phases"].items() if se[0] is not None and se[1] is not None and se[1] > se[0]}
    if not spans:
        return None
    pad = int(PAD_S * fs)
    a = max(0, min(s for s, _ in spans.values()) - pad)
    b = min(len(eeg), max(e for _, e in spans.values()) + pad)
    seg = np.asarray(eeg[a:b], dtype=np.float64) - np.mean(eeg[a:b])

    phases_raw, blink_times = None, None
    if an.blink_removal:
        art = blink_artifact(seg, fs, an.artifact_model)
        blinks_at = detect_blinks(art, fs) * fs + a  # absolute samples
        bt, off = [], 0.0
        for ph in protocol.phases:  # onto the planned timeline, phase by phase
            if ph.id in spans:
                s0, e0 = spans[ph.id]
                rel = (blinks_at[(blinks_at >= s0) & (blinks_at < e0)] - s0) / fs
                bt.append(off + rel[rel < ph.duration])
            off += ph.duration
        blink_times = np.concatenate(bt) if bt else np.empty(0)
        phases = _spectral_phases(seg - art, fs, a, spans, protocol, blinks_at)
        phases_raw = _spectral_phases(seg, fs, a, spans, protocol, blinks_at)
    else:
        phases = _spectral_phases(seg, fs, a, spans, protocol, np.empty(0))
    return TrialResult(trial["trial"], trial["condition"], trial.get("condition_label", trial["condition"]),
                       trial["status"], phases, dict(trial.get("ratings", {})), phases_raw, blink_times)


def _spectral_phases(seg: np.ndarray, fs: float, a: int, spans: dict, protocol: Protocol,
                     blinks_at: np.ndarray) -> dict[str, PhaseResult]:
    """Steps 2–5 of the module docstring for one version of the signal."""
    an = protocol.analysis
    y = condition_signal(seg, fs, notch=an.notch)
    y, fs2 = downsample(y, fs, 250.0)
    freqs = freqs_for(protocol)
    p = bin_mean(morlet_power(y, fs2, freqs), fs2, BIN_S)  # bins start at sample a
    nb = p.shape[1]

    def bins_of(s: int, e: int) -> slice:
        i0 = int(round((s - a) / fs / BIN_S))
        i1 = int(round((e - a) / fs / BIN_S))
        return slice(max(0, i0), min(nb, i1))

    # movement rejection against the baseline phase
    keep = np.ones(nb, bool)
    base_id = protocol.baseline_phase
    if an.reject_k and base_id in spans:
        total = np.nansum(p, axis=0)
        ref = total[bins_of(*spans[base_id])]
        if len(ref) >= 8:
            med = np.median(ref)
            mad = np.median(np.abs(ref - med))
            thr = max(med + an.reject_k * 1.4826 * mad, 4 * med)
            bad = total > thr
            grow = int(round(0.5 / BIN_S))
            for i in np.where(bad)[0]:
                keep[max(0, i - grow):i + grow + 1] = False
    p = np.where(keep[None, :], p, np.nan)

    def band_mean(tfr: np.ndarray, lo: float, hi: float) -> float:
        m = (freqs >= lo) & (freqs <= hi)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return float(np.nanmean(tfr[m]))

    phases = {}
    for ph in protocol.phases:
        if ph.id not in spans:
            continue
        s, e = spans[ph.id]
        sl = bins_of(s, e)
        tfr = p[:, sl]
        bp = {k: band_mean(tfr, lo, hi) for k, (lo, hi) in an.bands.items()}
        nbl = int(np.sum((blinks_at >= s) & (blinks_at < e)))
        rej = float(np.mean(~keep[sl])) if sl.stop > sl.start else 0.0
        phases[ph.id] = PhaseResult(ph.id, (e - s) / fs, tfr, bp, {}, nbl, rej)
    if base_id in phases:
        base = phases[base_id].band_power
        for r in phases.values():
            r.band_db = {k: _db(v, base[k]) for k, v in r.band_power.items()}
    return phases


def _db(v: float, ref: float) -> float:
    if not np.isfinite(v) or not np.isfinite(ref) or v <= 0 or ref <= 0:
        return float("nan")
    return float(10 * np.log10(v / ref))


def _smooth(x: np.ndarray, n: int) -> np.ndarray:
    """NaN-aware moving average over n bins."""
    if n <= 1:
        return x
    k = np.ones(n)
    ok = np.isfinite(x)
    num = np.convolve(np.where(ok, x, 0), k, "same")
    den = np.convolve(ok.astype(float), k, "same")
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def summarize(results: list[TrialResult], protocol: Protocol, raw: bool = False) -> Summary:
    """Condition averages. raw=True uses the analysis without blink removal."""
    an = protocol.analysis
    freqs = freqs_for(protocol)
    phase_bins = [int(round(ph.duration / BIN_S)) for ph in protocol.phases]
    total = sum(phase_bins)
    masks = {b: (freqs >= lo) & (freqs <= hi) for b, (lo, hi) in curve_bands(protocol).items()}
    base_id = protocol.baseline_phase
    b_mean = {b: {} for b in masks}
    b_sem = {b: {} for b in masks}

    tfr_db, f_mean, f_sem, n_tr, phase_db, ratings, blinks = {}, {}, {}, {}, {}, {}, {}
    for c in protocol.conditions:
        maps, curves = [], {b: [] for b in masks}
        phase_db[c.id] = {ph.id: [] for ph in protocol.phases}
        ratings[c.id] = {r.id: [] for r in protocol.after_trial.ratings}
        for r in results:
            pm = r.phases_raw if raw else r.phases
            if pm is None or r.condition != c.id or r.status not in USE_STATUS or base_id not in pm:
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                base = np.nanmean(pm[base_id].tfr, axis=1)  # (F,)
            if not np.all(np.isfinite(base)):
                continue
            full = np.full((len(freqs), total), np.nan)
            off = 0
            for ph, nbins in zip(protocol.phases, phase_bins):
                if ph.id in pm:
                    t = pm[ph.id].tfr[:, :nbins]
                    full[:, off:off + t.shape[1]] = t
                off += nbins
            with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN bins (rejected) are expected
                maps.append(full / base[:, None])
                for b, fmask in masks.items():
                    band_t = np.nanmean(full[fmask], axis=0) if fmask.any() else np.full(total, np.nan)
                    ratio = _smooth(band_t / np.mean(base[fmask]), int(round(1.0 / BIN_S)))
                    curves[b].append(10 * np.log10(ratio))
            for ph in protocol.phases:
                if ph.id in pm:
                    phase_db[c.id][ph.id].append(pm[ph.id].band_db.get(an.focus_band, float("nan")))
            for k, v in r.ratings.items():
                ratings[c.id].setdefault(k, []).append(v)
        n_tr[c.id] = len(maps)
        blinks[c.id] = [r.blink_times for r in results
                        if r.condition == c.id and r.status in USE_STATUS and r.blink_times is not None]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            if maps:
                tfr_db[c.id] = 10 * np.log10(np.nanmean(np.stack(maps), axis=0))
                for b in masks:
                    cs = np.stack(curves[b])
                    b_mean[b][c.id] = np.nanmean(cs, axis=0)
                    cnt = np.sum(np.isfinite(cs), axis=0)
                    b_sem[b][c.id] = np.where(cnt > 1, np.nanstd(cs, axis=0, ddof=1) / np.sqrt(np.maximum(cnt, 1)),
                                              np.nan)
            else:
                tfr_db[c.id] = np.full((len(freqs), total), np.nan)
                for b in masks:
                    b_mean[b][c.id] = b_sem[b][c.id] = np.full(total, np.nan)
    f_mean, f_sem = b_mean[an.focus_band], b_sem[an.focus_band]

    return Summary(freqs, BIN_S, [p.id for p in protocol.phases], [p.label for p in protocol.phases],
                   phase_bins, [(c.id, c.label) for c in protocol.conditions], an.focus_band,
                   tfr_db, f_mean, f_sem, n_tr, phase_db, ratings, base_id,
                   {r.id: r.question for r in protocol.after_trial.ratings}, protocol.marker_times(), blinks,
                   band_mean=b_mean, band_sem=b_sem)


WITHOUT_REMOVAL = "除去なし"


def summaries(results: list[TrialResult], protocol: Protocol) -> list[tuple[str, Summary]]:
    """[(label, Summary)] — with artifact removal first, then without, when both were analysed."""
    from .media import strips
    if any(r.phases_raw is not None for r in results):
        from .processing.blink import MODELS
        label = MODELS[protocol.analysis.artifact_model][0]
        pairs = [(f"除去あり（{label}）", summarize(results, protocol)),
                 (WITHOUT_REMOVAL, summarize(results, protocol, raw=True))]
    else:
        pairs = [(WITHOUT_REMOVAL, summarize(results, protocol))]
    stills = strips(protocol)
    for _label, sm in pairs:
        sm.strips = stills
    return pairs


def metrics_rows(results: list[TrialResult], protocol: Protocol) -> list[dict]:
    """One row per trial × phase × analysis version (blink_removal = yes / no)."""
    rows = []
    for r in results:
        versions = [("yes" if r.phases_raw is not None else "no", r.phases)]
        if r.phases_raw is not None:
            versions.append(("no", r.phases_raw))
        for tag, phases in versions:
            for pid, ph in phases.items():
                row = {"trial": r.trial, "condition": r.condition, "condition_label": r.label, "status": r.status,
                       "phase": pid, "blink_removal": tag, "duration_s": round(ph.duration, 3),
                       "rejected_frac": round(ph.rejected, 3), "blinks": ph.blinks,
                       "blinks_per_min": round(ph.blinks / ph.duration * 60, 2) if ph.duration else ""}
                for k in protocol.analysis.bands:
                    row[f"{k}_uv2"] = ph.band_power.get(k, float("nan"))
                    row[f"{k}_db_vs_{protocol.baseline_phase}"] = ph.band_db.get(k, float("nan"))
                for k, v in r.ratings.items():
                    row[f"rating_{k}"] = v
                rows.append(row)
    return rows


def analyze_session(folder: str | Path, save: bool = True, progress=None):
    """Analyse a recorded session folder; optionally write results/ (figures + CSV).
    Returns (session, trial results, summary of the main analysis)."""
    from .io import load_session

    s = load_session(folder)
    results = []
    usable = [t for t in s.trials if t["phases"]]
    for i, t in enumerate(usable):
        r = analyze_trial(s.eeg, s.fs, t, s.protocol)
        if r:
            results.append(r)
        if progress:
            progress((i + 1) / max(1, len(usable)))
    if save:
        save_results(Path(folder), results, s.protocol)
    return s, results, summarize(results, s.protocol)


def save_results(folder: Path, results: list[TrialResult], protocol: Protocol) -> Path:
    from . import plots

    out = folder / "results"
    out.mkdir(exist_ok=True)
    rows = metrics_rows(results, protocol)
    if rows:
        cols = list(dict.fromkeys(k for row in rows for k in row))
        with open(out / "metrics.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    pairs = summaries(results, protocol)
    main = pairs[0][1]
    arrays, info = {"freqs": main.freqs, "times": main.times}, {}
    for label, sm in pairs:
        key = "no_blink_removal" if label == WITHOUT_REMOVAL else "blink_removed"
        for k, v in sm.tfr_db.items():
            arrays[f"{key}_tfr_db_{k}"] = v
            arrays[f"{key}_focus_mean_{k}"] = sm.focus_mean[k]
            arrays[f"{key}_focus_sem_{k}"] = sm.focus_sem[k]
        info[key] = {"n_trials": sm.n_trials,
                     "phase_mean_db": {c: {p: _nanmean(v) for p, v in d.items()} for c, d in sm.phase_db.items()}}
    np.savez_compressed(out / "summary.npz", **arrays)
    (out / "summary.json").write_text(json.dumps({
        "phases": main.phase_ids, "focus_band": main.focus_band, "baseline": protocol.baseline_phase,
        "artifact_model": protocol.analysis.artifact_model if protocol.analysis.blink_removal else None, **info,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    from .group import write_session_file
    write_session_file(out / "group.npz", results, main, protocol)
    figures = [("tfr", plots.tfr_figure(pairs)), ("timecourse", plots.timecourse_figure(pairs)),
               ("phase_means", plots.phase_means_figure(pairs))]
    figures += [(f"timecourse_{b}", plots.timecourse_figure(pairs, band=b)) for b in main.band_mean
                if b != main.focus_band]
    for name, fig in figures:
        fig.savefig(out / f"{name}.png", dpi=150)
        fig.savefig(out / f"{name}.pdf")
    return out


def _nanmean(v: list[float]) -> float | None:
    v = [x for x in v if np.isfinite(x)]
    return float(np.mean(v)) if v else None
