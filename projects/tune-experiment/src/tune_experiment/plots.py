"""Result figures (matplotlib) — used in the app and saved to results/ as PNG + PDF.

Every figure takes a list of (label, Summary) and draws them side by side —
normally "with blink removal" and "without" — on shared scales. Conditions keep
the same colour, marker and line style everywhere; colours come from colors.py,
the same palette as the app.
"""
from __future__ import annotations

import warnings

import matplotlib
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure  # no pyplot: figures work in the app and headless alike

from .analysis import Summary
from .colors import CONDITIONS, DIVERGING, GRID, INK, MUTED, SURFACE

MARKERS = ["o", "s", "^", "D", "v", "P", "X"]
LINES = ["-", "--", "-.", ":", (0, (5, 1)), (0, (3, 1, 1, 1)), (0, (1, 1))]
BAND_NAMES = {"alpha": "α", "theta": "θ", "beta": "β", "delta": "δ", "gamma": "γ"}
# grey = no data (rejected in every trial)
CMAP = LinearSegmentedColormap.from_list("tune_experiment_diverging", DIVERGING).with_extremes(bad="#e9ebee")

_JP_FONTS = ["Hiragino Sans", "Hiragino Kaku Gothic ProN", "Yu Gothic", "Meiryo", "Noto Sans CJK JP",
             "Noto Sans JP", "MS Gothic", "IPAexGothic", "IPAGothic", "TakaoGothic"]


def _setup() -> None:
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in _JP_FONTS:
        if name in have:
            matplotlib.rcParams["font.family"] = [name, "DejaVu Sans"]
            break
    matplotlib.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "text.color": INK, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "axes.linewidth": 0.8,
        "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelcolor": MUTED, "ytick.labelcolor": MUTED,
        "axes.titlesize": 10.5, "axes.titleweight": "bold", "axes.titlecolor": INK, "font.size": 9.5,
        "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
    })


_setup()


def style(i: int) -> dict:
    return {"color": CONDITIONS[i % len(CONDITIONS)], "marker": MARKERS[i % len(MARKERS)], "ls": LINES[i % len(LINES)]}


def band_name(b: str) -> str:
    return BAND_NAMES.get(b, b)


def _pairs(x) -> list[tuple[str, Summary]]:
    return [("", x)] if isinstance(x, Summary) else list(x)


def _new(fig: Figure | None, size: tuple[float, float]) -> Figure:
    fig = fig or Figure(figsize=size)
    fig.clear()
    fig.set_layout_engine("constrained")
    return fig


def _phase_guides(ax, s: Summary, labels: bool) -> None:
    edges = [0.0] + s.boundaries
    for x in edges[1:-1]:
        ax.axvline(x, color=MUTED, lw=0.8, ls=(0, (4, 3)))
    for t, _lab in s.markers:  # e.g. the event in a video
        ax.axvline(t, color=INK, lw=1.0, ls=(0, (1, 2)))
    if labels:
        for (a, b), lab in zip(zip(edges[:-1], edges[1:]), s.phase_labels):
            ax.text((a + b) / 2, 1.015, lab, ha="center", va="bottom", color=MUTED, fontsize=9,
                    transform=ax.get_xaxis_transform())
        for t, lab in s.markers:
            if lab:
                ax.text(t, 0.985, f" {lab}", ha="left", va="top", color=INK, fontsize=8.5,
                        transform=ax.get_xaxis_transform())


def _column_title(ax, label: str) -> None:
    if label:
        ax.set_title(label, loc="left", pad=20)  # above the phase labels


STACK_LIMIT = 4  # up to this many time–frequency panels are stacked full-width


def _strip_conditions(s: Summary) -> list[tuple[int, str, str]]:
    """Conditions that have video stills: [(index, id, label)] (at most 3 are shown)."""
    return [(i, cid, lab) for i, (cid, lab) in enumerate(s.conditions) if s.strips.get(cid)][:3]


def _strip_height(fig: Figure, s: Summary) -> float:
    """Height (inches) that shows the stills at about their own aspect ratio."""
    rows = _strip_conditions(s)
    if not rows:
        return 0.0
    t0, t1, img = s.strips[rows[0][1]][0]
    total = s.times[-1] + s.bin_s / 2 if len(s.times) else 1.0
    width_in = 0.80 * fig.get_figwidth() * (t1 - t0) / total  # axes take ~80 % of the figure width
    return float(np.clip(width_in * img.shape[0] / img.shape[1], 0.3, 1.1))


def _draw_strips(axes, s: Summary) -> None:
    """Film strips: what was on the screen when (one row per condition with a video)."""
    rows = _strip_conditions(s)
    for ax, (i, cid, lab) in zip(axes, rows):
        ax.set_facecolor("#000000")
        for t0, t1, img in s.strips[cid]:
            ax.imshow(img, extent=(t0, t1, 0, 1), aspect="auto", interpolation="bilinear", zorder=2)
            ax.axvline(t0, color="#000000", lw=1.2, zorder=3)
        ax.set_ylim(0, 1)
        ax.set_yticks([])
        ax.tick_params(axis="x", length=0)
        for sp in ax.spines.values():
            sp.set_visible(False)
        if len(rows) > 1:
            ax.set_ylabel(lab, rotation=0, ha="right", va="center", color=style(i)["color"], fontsize=8.5)


def _raster(ax, s: Summary) -> int:
    """Blink raster: one row per trial, grouped by condition. Returns the number of rows."""
    row = 0
    for i, (cid, _lab) in enumerate(s.conditions):
        st = style(i)
        trials = s.blinks.get(cid, [])
        if sum(len(t) for t in trials):
            xs = np.concatenate(trials)
            ys = np.concatenate([np.full(len(t), row + k) for k, t in enumerate(trials)])
            ax.scatter(xs, ys, marker="|", s=40 if len(trials) < 12 else 26, lw=1.2, color=st["color"])
        if trials:
            ax.axhspan(row - 0.5, row + len(trials) - 0.5, color=st["color"], alpha=0.05, lw=0)
        row += len(trials)
    ax.set_ylim(row - 0.5 if row else 0.5, -0.5)
    ax.set_yticks([])
    return row


def _rows(fig: Figure, s: Summary, heights: list[float]):
    """Subplots sharing the time axis: film-strip rows (if any) on top, then rows of
    the given relative heights. Returns (strip_axes, other_axes)."""
    n_strip = len(_strip_conditions(s))
    strip_h = _strip_height(fig, s)
    if n_strip:
        rest = max(1.0, fig.get_figheight() - 1.0 - n_strip * strip_h)  # inches left for the other rows
        heights = [strip_h] * n_strip + [rest * h / sum(heights) for h in heights]
    axes = fig.subplots(len(heights), 1, sharex=True, squeeze=False, gridspec_kw={"height_ratios": heights})[:, 0]
    _draw_strips(axes[:n_strip], s)
    return list(axes[:n_strip]), list(axes[n_strip:])


def tfr_figure(summaries, fig: Figure | None = None) -> Figure:
    """Time–frequency maps on one colour scale. Up to four panels (analysis versions ×
    conditions) are stacked full-width under the film strip; more are laid out as a
    grid (rows = conditions, columns = versions)."""
    pairs = _pairs(summaries)
    s0 = pairs[0][1]
    conds = s0.conditions
    panels = [(label, s, cid, lab) for label, s in pairs for cid, lab in conds]
    stacked = len(panels) <= STACK_LIMIT
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        vals = np.concatenate([v[np.isfinite(v)].ravel() for _, s in pairs for v in s.tfr_db.values()] or [np.zeros(1)])
    lim = max(float(np.nanpercentile(np.abs(vals), 98)) if vals.size else 1.0, 0.5)
    t = np.arange(len(s0.times) + 1) * s0.bin_s
    df = s0.freqs[1] - s0.freqs[0] if len(s0.freqs) > 1 else 1
    f = np.concatenate([s0.freqs - df / 2, [s0.freqs[-1] + df / 2]])

    def draw(ax, label, s, cid, lab, guides_labels):
        mesh = ax.pcolormesh(t, f, np.ma.masked_invalid(s.tfr_db[cid]), cmap=CMAP, vmin=-lim, vmax=lim,
                             shading="flat", rasterized=True)
        ax.text(0.006, 0.95, "　".join(x for x in (f"{lab}（n = {s.n_trials[cid]}）", label) if x),
                transform=ax.transAxes, va="top", ha="left", color=INK, fontsize=9.5,
                bbox=dict(boxstyle="round,pad=0.25", fc=SURFACE, ec="none", alpha=0.88))
        _phase_guides(ax, s, labels=guides_labels)
        ax.spines[["top", "right"]].set_visible(True)
        return mesh

    if stacked:
        fig = _new(fig, (10, 2.3 * len(panels) + 1.0 + 0.8 * len(_strip_conditions(s0))))
        strip_axes, axes = _rows(fig, s0, [1.0] * len(panels))
        for k, (ax, (label, s, cid, lab)) in enumerate(zip(axes, panels)):
            mesh = draw(ax, label, s, cid, lab, guides_labels=k == 0 and not strip_axes)
            ax.set_ylabel("周波数 (Hz)")
        if strip_axes:
            _phase_guides(strip_axes[0], s0, labels=True)
        axes[-1].set_xlabel("時間 (s)")
        all_axes = strip_axes + axes
    else:
        fig = _new(fig, (4.6 * len(pairs) + 1.4, 2.0 * len(conds) + 1.0))
        grid = fig.subplots(len(conds), len(pairs), sharex=True, sharey=True, squeeze=False)
        for j, (label, s) in enumerate(pairs):
            for i, (cid, lab) in enumerate(conds):
                mesh = draw(grid[i, j], "", s, cid, lab, guides_labels=i == 0)
                if j == 0:
                    grid[i, j].set_ylabel("周波数 (Hz)")
            _column_title(grid[0, j], label)
            grid[-1, j].set_xlabel("時間 (s)")
        all_axes = list(grid.ravel())
    cb = fig.colorbar(mesh, ax=all_axes, shrink=0.85, pad=0.015, aspect=30)
    cb.outline.set_edgecolor(MUTED)
    cb.set_label(f"パワー変化 (dB, {s0.phase_labels[s0.phase_ids.index(s0.baseline)]}比)")
    return fig


def timecourse_figure(summaries, fig: Figure | None = None, band: str | None = None) -> Figure:
    """Everything that runs along the trial's time axis, stacked full-width: the film
    strip, when the participant blinked (one row per trial), and the power of one
    band (default: the focus band) for each analysis version."""
    pairs = _pairs(summaries)
    s0 = pairs[0][1]
    band = band or s0.focus_band
    has_blinks = any(len(v) for v in s0.blinks.values())
    n_strip = len(_strip_conditions(s0))
    fig = _new(fig, (10, 2.6 * len(pairs) + (1.3 if has_blinks else 0) + 0.8 * n_strip + 0.9))
    strip_axes, axes = _rows(fig, s0, ([0.55] if has_blinks else []) + [1.0] * len(pairs))
    total = s0.times[-1] + s0.bin_s / 2 if len(s0.times) else 1.0
    top = (strip_axes + axes)[0]
    if has_blinks:
        ax_r = axes.pop(0)
        n = _raster(ax_r, s0)
        ax_r.set_ylabel(f"瞬き\n（1 行 = 1 試行、計 {n}）")
        _phase_guides(ax_r, s0, labels=ax_r is top)
    handles = []
    for j, (ax, (label, s)) in enumerate(zip(axes, pairs)):
        t = s.times
        for i, (cid, lab) in enumerate(s.conditions):
            st = style(i)
            m, e = _band(s, band, cid)
            (h,) = ax.plot(t, m, color=st["color"], ls=st["ls"], lw=2, label=lab)
            ax.fill_between(t, m - e, m + e, color=st["color"], alpha=0.15, lw=0)
            if j == 0:
                handles.append(h)
        ax.axhline(0, color=MUTED, lw=0.8)
        _phase_guides(ax, s, labels=ax is top)
        if label:
            ax.text(0.006, 0.95, label, transform=ax.transAxes, va="top", ha="left", color=INK, fontsize=9.5,
                    bbox=dict(boxstyle="round,pad=0.25", fc=SURFACE, ec="none", alpha=0.88))
        ax.set_ylabel(f"{band_name(band)} パワー変化 (dB)")
        ax.grid(axis="y", color=GRID, lw=0.6)
    if strip_axes:
        _phase_guides(strip_axes[0], s0, labels=True)
    if len(axes) > 1:  # same dB scale for the versions
        lo = min(a.get_ylim()[0] for a in axes)
        hi = max(a.get_ylim()[1] for a in axes)
        for a in axes:
            a.set_ylim(lo, hi)
    axes[-1].set_xlabel("時間 (s)")
    axes[-1].set_xlim(0, total)
    fig.legend(handles=handles, loc="outside right upper")
    return fig


def phase_means_figure(summaries, fig: Figure | None = None) -> Figure:
    pairs = _pairs(summaries)
    s0 = pairs[0][1]
    rids = list(s0.rating_labels) or list(next(iter(s0.ratings.values()), {}).keys())
    fig = _new(fig, (4.2 * len(pairs) + 1.9 * len(rids) + 0.6, 3.6))
    axes = fig.subplots(1, len(pairs) + len(rids), squeeze=False,
                        gridspec_kw={"width_ratios": [3.0] * len(pairs) + [1.2] * len(rids)})[0]
    nc = len(s0.conditions)
    width = 0.7 / max(1, nc)
    for j, (label, s) in enumerate(pairs):
        ax = axes[j]
        rng = np.random.default_rng(0)
        for i, (cid, lab) in enumerate(s.conditions):
            st = style(i)
            for k, pid in enumerate(s.phase_ids):
                x0 = k + (i - (nc - 1) / 2) * width
                v = np.array([x for x in s.phase_db[cid][pid] if np.isfinite(x)])
                if v.size:
                    ax.scatter(x0 + rng.uniform(-width * 0.25, width * 0.25, v.size), v, s=10,
                               color=st["color"], alpha=0.35, lw=0)
                    e = v.std(ddof=1) / np.sqrt(v.size) if v.size > 1 else 0
                    ax.errorbar(x0, v.mean(), yerr=e, fmt=st["marker"], color=st["color"], ms=7, capsize=3, lw=1.5,
                                mec=SURFACE, mew=1, label=lab if k == 0 else None, zorder=3)
        ax.axhline(0, color=MUTED, lw=0.8)
        ax.set_xticks(range(len(s.phase_ids)), s.phase_labels)
        ax.set_title(label or "フェーズごとの平均", loc="left")
        ax.grid(axis="y", color=GRID, lw=0.6)
        if j == 0:
            ax.set_ylabel(f"{band_name(s.focus_band)} パワー変化 (dB)\n点: 各試行、エラーバー: SEM")
            ax.legend()
        else:
            ax.sharey(axes[0])
    for ax2, rid in zip(axes[len(pairs):], rids):  # one panel per rating: scales differ (VAS 0–100, Likert 1–7 …)
        for i, (cid, lab) in enumerate(s0.conditions):
            st = style(i)
            v = np.array(s0.ratings[cid].get(rid, []), dtype=float)
            if v.size:
                e = v.std(ddof=1) / np.sqrt(v.size) if v.size > 1 else 0
                ax2.errorbar(i, v.mean(), yerr=e, fmt=st["marker"], color=st["color"], ms=7, capsize=3,
                             mec=SURFACE, mew=1)
        ax2.set_xticks(range(nc), [lab for _, lab in s0.conditions])
        ax2.set_xlim(-0.6, nc - 0.4)
        ax2.set_title(s0.rating_labels.get(rid, rid), loc="left")
        ax2.grid(axis="y", color=GRID, lw=0.6)
    return fig


def _band(s: Summary, band: str, cid: str):
    """(mean, sem) time course of a band for one condition."""
    if band in s.band_mean:
        return s.band_mean[band][cid], s.band_sem[band][cid]
    return s.focus_mean[cid], s.focus_sem[cid]


def group_figure(g, fig: Figure | None = None, band: str | None = None) -> Figure:
    """Accumulated over participants (see group.py): when people blink, how often,
    and the focus-band (e.g. α) time course, all on the trial's timeline."""
    s = g.summary
    band = band or s.focus_band
    fig = _new(fig, (10, 7.2 + 0.8 * len(_strip_conditions(s))))
    strip_axes, (ax_r, ax_b, ax_a) = _rows(fig, s, [1.3, 1.0, 1.4])
    total = s.times[-1] + s.bin_s / 2 if len(s.times) else 1.0
    handles = []

    # 1. raster: one row per trial, all participants, grouped by condition
    row = _raster(ax_r, s)
    ax_r.set_ylabel(f"瞬き\n（1 行 = 1 試行、計 {row}）")

    # 2. blink rate over time
    width = 0.5
    edges = np.arange(0, total + width, width)
    for i, (cid, lab) in enumerate(s.conditions):
        st = style(i)
        trials = g.blinks.get(cid, [])
        if not trials:
            continue
        counts = np.histogram(np.concatenate(trials) if sum(len(t) for t in trials) else np.empty(0), edges)[0]
        rate = np.convolve(counts / (len(trials) * width) * 60, np.ones(3) / 3, "same")
        ax_b.plot(edges[:-1] + width / 2, rate, color=st["color"], ls=st["ls"], lw=2)
    ax_b.set_ylabel("瞬きの頻度\n（回/分）")
    ax_b.set_ylim(bottom=0)
    ax_b.grid(axis="y", color=GRID, lw=0.6)

    # 3. focus band: mean ± SEM over participants; the latest participant as a thin line
    t = s.times
    for i, (cid, lab) in enumerate(s.conditions):
        st = style(i)
        m, e = _band(s, band, cid)
        (h,) = ax_a.plot(t, m, color=st["color"], ls=st["ls"], lw=2.2, label=f"{lab}（{g.n_sessions[cid]} 人）")
        ax_a.fill_between(t, m - e, m + e, color=st["color"], alpha=0.15, lw=0)
        handles.append(h)
        if g.latest and cid in g.latest.get(band, {}) and len(g.sessions) > 1:
            ax_a.plot(t, g.latest[band][cid], color=st["color"], lw=0.9, alpha=0.75)
    if g.latest and len(g.sessions) > 1:
        (h,) = ax_a.plot([], [], color=MUTED, lw=0.9, label="細線: 今回の参加者")
        handles.append(h)
    ax_a.axhline(0, color=MUTED, lw=0.8)
    ax_a.set_ylabel(f"{band_name(band)} パワー変化 (dB)\n平均 ± SEM（参加者間）")
    ax_a.set_xlabel("時間 (s)")
    ax_a.grid(axis="y", color=GRID, lw=0.6)
    ax_a.set_xlim(0, total)
    top = (strip_axes + [ax_r])[0]
    for ax in (top, ax_r, ax_b, ax_a):
        _phase_guides(ax, s, labels=ax is top)
    top.set_title(f"{g.protocol_name} — 参加者 {len(g.sessions)} 人の蓄積", loc="left", pad=20)
    fig.legend(handles=handles, loc="outside right upper")
    return fig
