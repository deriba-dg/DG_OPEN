"""Accumulating results over participants (e.g. a demo booth at a conference).

Every analysed session writes results/group.npz — a small file with, per
condition, the focus-band time course, the time–frequency map and the blink
times of every trial, all on the trial's planned timeline. `aggregate()` reads
those files from all sessions in an output folder that ran the same protocol
(same name, phases and analysis grid) and combines them:

  * blink times of every trial of every participant (raster + rate over time)
  * focus-band (e.g. α) time course: mean ± SEM over participants
    (each participant counts once, whatever their number of trials)
  * time–frequency map: mean over participants

Sessions recorded before this file existed need `tune-experiment analyze <folder>` once.
"""
from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .analysis import USE_STATUS, Summary, TrialResult
from .protocol import Protocol
from .recorder import safe_name


def write_session_file(path: Path, results: list[TrialResult], summary: Summary, protocol: Protocol) -> None:
    arrays = {}
    for cid, _lab in summary.conditions:
        arrays[f"focus__{cid}"] = summary.focus_mean[cid]
        for b, curves in summary.band_mean.items():
            arrays[f"band__{b}__{cid}"] = curves[cid]
        arrays[f"tfr__{cid}"] = summary.tfr_db[cid]
        used = [r for r in results if r.condition == cid and r.status in USE_STATUS and r.blink_times is not None]
        arrays[f"blink_t__{cid}"] = np.concatenate([r.blink_times for r in used]) if used else np.empty(0)
        arrays[f"blink_k__{cid}"] = (np.concatenate([np.full(len(r.blink_times), k) for k, r in enumerate(used)])
                                     if used else np.empty(0))
        arrays[f"blink_n__{cid}"] = np.array(len(used))
    meta = {"protocol_name": protocol.name, "conditions": summary.conditions, "n_trials": summary.n_trials,
            "phase_ids": summary.phase_ids, "phase_labels": summary.phase_labels, "phase_bins": summary.phase_bins,
            "bin_s": summary.bin_s, "freqs": [float(f) for f in summary.freqs], "focus_band": summary.focus_band,
            "bands": list(summary.band_mean) or [summary.focus_band],
            "baseline": summary.baseline, "markers": summary.markers,
            "artifact_model": protocol.analysis.artifact_model if protocol.analysis.blink_removal else None}
    np.savez_compressed(path, meta=np.array(json.dumps(meta, ensure_ascii=False)), **arrays)


@dataclass
class Group:
    protocol_name: str
    sessions: list[dict]  # {folder, participant, started}
    summary: Summary  # group-level: focus mean/SEM over participants, mean TFR
    blinks: dict[str, list[np.ndarray]]  # condition -> one array of blink times per trial (all participants)
    n_sessions: dict[str, int]  # condition -> participants contributing
    latest: dict[str, dict[str, np.ndarray]] | None  # the newest session's own curves: band -> condition
    skipped: list[str]  # session folders that could not be used, with the reason


def aggregate(out_dir: str | Path, protocol: Protocol) -> Group | None:
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        return None
    ref = None
    sessions, skipped = [], []
    curves: dict[str, dict[str, list]] = {}  # band -> condition -> [(session, curve)]
    tfr: dict[str, list] = {}
    blinks: dict[str, list] = {}
    for folder in sorted(p for p in out_dir.iterdir() if p.is_dir() and (p / "session.json").exists()):
        try:
            info = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if info.get("protocol_name") != protocol.name:
            continue
        gf = folder / "results" / "group.npz"
        if not gf.exists():
            skipped.append(f"{folder.name}: 未解析（tune-experiment analyze で解析できます）")
            continue
        try:
            z = np.load(gf, allow_pickle=False)
            meta = json.loads(str(z["meta"]))
        except (OSError, ValueError, KeyError):
            skipped.append(f"{folder.name}: 読めません")
            continue
        key = (meta["phase_ids"], meta["phase_bins"], meta["freqs"], meta["focus_band"],
               [c[0] for c in meta["conditions"]], meta.get("artifact_model"))
        if ref is None:
            ref = (key, meta)
        elif key != ref[0]:
            skipped.append(f"{folder.name}: フェーズ・解析設定・除去モデルのどれかが違います")
            continue
        used_any = False
        for cid, _lab in meta["conditions"]:
            if int(meta["n_trials"].get(cid, 0)) < 1:
                continue
            used_any = True
            for b in meta.get("bands", [meta["focus_band"]]):
                name = f"band__{b}__{cid}" if f"band__{b}__{cid}" in z.files else (
                    f"focus__{cid}" if b == meta["focus_band"] else None)
                if name:
                    curves.setdefault(b, {}).setdefault(cid, []).append((folder.name, z[name]))
            tfr.setdefault(cid, []).append(z[f"tfr__{cid}"])
            bt, bk = z[f"blink_t__{cid}"], z[f"blink_k__{cid}"]
            for k in range(int(z[f"blink_n__{cid}"])):
                blinks.setdefault(cid, []).append(bt[bk == k])
        if used_any:
            sessions.append({"folder": folder, "participant": info.get("participant", ""),
                             "started": info.get("started", "")})
    if ref is None or not sessions:
        return None
    meta = ref[1]
    total = int(sum(meta["phase_bins"]))
    freqs = np.array(meta["freqs"])
    focus = meta["focus_band"]
    bands = [focus] + [b for b in curves if b != focus]
    b_mean = {b: {} for b in bands}
    b_sem = {b: {} for b in bands}
    tfr_db, n_sess = {}, {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for cid, _lab in meta["conditions"]:
            n_sess[cid] = len(tfr.get(cid, []))
            tfr_db[cid] = (np.nanmean(np.stack(tfr[cid]), axis=0) if tfr.get(cid)
                           else np.full((len(freqs), total), np.nan))
            for b in bands:
                rows = [c for _n, c in curves.get(b, {}).get(cid, [])]
                if rows:
                    m = np.stack(rows)
                    b_mean[b][cid] = np.nanmean(m, axis=0)
                    cnt = np.sum(np.isfinite(m), axis=0)
                    b_sem[b][cid] = np.where(cnt > 1, np.nanstd(m, axis=0, ddof=1) / np.sqrt(np.maximum(cnt, 1)),
                                             np.nan)
                else:
                    b_mean[b][cid] = b_sem[b][cid] = np.full(total, np.nan)
    f_mean, f_sem = b_mean[focus], b_sem[focus]
    summary = Summary(freqs, float(meta["bin_s"]), list(meta["phase_ids"]), list(meta["phase_labels"]),
                      [int(b) for b in meta["phase_bins"]], [tuple(c) for c in meta["conditions"]], meta["focus_band"],
                      tfr_db, f_mean, f_sem, dict(n_sess), {}, {}, meta["baseline"], {},
                      [tuple(m) for m in meta.get("markers", [])], band_mean=b_mean, band_sem=b_sem)
    from .media import strips
    summary.strips = strips(protocol)
    summary.blinks = blinks
    newest = max(sessions, key=lambda s: s["started"])["folder"].name
    latest = {b: {cid: c for cid, rows in per.items() for name, c in rows if name == newest}
              for b, per in curves.items()}
    return Group(protocol.name, sessions, summary, blinks, n_sess, latest or None, skipped)


def group_folder(out_dir: str | Path, protocol: Protocol) -> Path:
    return Path(out_dir) / f"_group_{safe_name(protocol.name)}"


def save_group(g: Group, out_dir: str | Path, protocol: Protocol) -> Path:
    """Write the accumulated figures (PNG + PDF) and the list of sessions used."""
    from . import plots

    out = group_folder(out_dir, protocol)
    out.mkdir(parents=True, exist_ok=True)
    figures = [("group", plots.group_figure(g)), ("group_tfr", plots.tfr_figure([("参加者平均", g.summary)]))]
    figures += [(f"group_{b}", plots.group_figure(g, band=b)) for b in g.summary.band_mean if b != g.summary.focus_band]
    for name, fig in figures:
        fig.savefig(out / f"{name}.png", dpi=150)
        fig.savefig(out / f"{name}.pdf")
    (out / "sessions.json").write_text(json.dumps({
        "protocol": g.protocol_name, "participants": len(g.sessions),
        "sessions": [{"folder": s["folder"].name, "participant": s["participant"], "started": s["started"]}
                     for s in g.sessions], "skipped": g.skipped}, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
