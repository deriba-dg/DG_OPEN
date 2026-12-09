from tune_experiment.analysis import analyze_session
from tune_experiment.simulate import run_simulated


def test_recovers_simulated_alpha_effect(tmp_path):
    # The simulated device raises post-phase alpha for the 1st condition (×1.5)
    # more than for the 2nd (×1.25) and not for the 3rd; during-phase alpha drops.
    folder = run_simulated(None, tmp_path, reps=4, seed=2)
    s_, results, s = analyze_session(folder)
    assert s.n_trials == {"A": 4, "B": 4, "none": 4}
    post = {c: sum(v["post"]) / len(v["post"]) for c, v in s.phase_db.items()}
    during = {c: sum(v["during"]) / len(v["during"]) for c, v in s.phase_db.items()}
    assert post["A"] > post["B"] > post["none"]
    assert post["A"] > 1.5
    assert all(v < -1.0 for v in during.values())
    for name in ("tfr", "timecourse", "phase_means"):
        assert (folder / "results" / f"{name}.png").exists()
    assert (folder / "results" / "metrics.csv").exists()
    # both versions are analysed: with and without blink removal
    from tune_experiment.analysis import metrics_rows, summaries
    assert [label for label, _ in summaries(results, s_.protocol)] == ["除去あり（瞬き除去・直接推定）", "除去なし"]
    assert {r["blink_removal"] for r in metrics_rows(results, s_.protocol)} == {"yes", "no"}
    # time courses exist for the focus band first, then δ θ β, and are written as figures
    assert list(s.band_mean) == ["alpha", "delta", "theta", "beta"]
    assert s.band_mean["alpha"]["A"] is s.focus_mean["A"] and s.band_mean["theta"]["A"].shape == s.focus_mean["A"].shape
    for b in ("delta", "theta", "beta"):
        assert (folder / "results" / f"timecourse_{b}.png").exists()


def test_accumulating_over_participants(tmp_path):
    from tune_experiment import protocol as P
    from tune_experiment.group import aggregate, save_group

    p = P.load([f for f in P.builtin_protocols() if f.name == "video_viewing_comparison.yaml"][0])
    for c in p.conditions:
        c.media = {}
    p.phases[1].markers = [[2.5, "イベント"]]
    pf = tmp_path / "proto.yaml"
    p.save(pf)
    for k in range(3):
        analyze_session(run_simulated(str(pf), tmp_path / "data", seed=k, participant=f"P{k + 1:03d}"))
    # a session of another protocol in the same folder is left out
    analyze_session(run_simulated(None, tmp_path / "data", reps=1, seed=9, participant="X"))
    p = P.load(pf)
    g = aggregate(tmp_path / "data", p)
    assert len(g.sessions) == 3 and g.n_sessions == {"A": 3, "B": 3} and not g.skipped
    assert len(g.blinks["A"]) == 6  # 3 participants × 2 trials, one array of blink times each
    assert all((b >= 0).all() and (b < 15).all() for b in g.blinks["A"])
    assert g.summary.markers == [(7.5, "イベント")] and set(g.latest["alpha"]) == {"A", "B"}
    assert set(g.summary.band_mean) == {"alpha", "delta", "theta", "beta"} and set(g.latest) == set(g.summary.band_mean)
    out = save_group(g, tmp_path / "data", p)
    assert (out / "group.png").exists() and (out / "group_tfr.png").exists()
    assert (out / "group_theta.png").exists()


def test_film_strip_and_individual_blink_raster(tmp_path):
    import shutil
    import subprocess

    from tune_experiment import media, plots
    from tune_experiment import protocol as P
    from tune_experiment.analysis import summaries

    exe = media.ffmpeg_exe()
    if exe is None:
        import pytest
        pytest.skip("no ffmpeg")
    clip = tmp_path / "clip.mp4"
    subprocess.run([exe, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=20",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    p = P.from_dict({
        "name": "video demo", "repetitions": 3,
        "conditions": [{"id": "video", "label": "映像", "media": {"watch": str(clip)}}],
        "phases": [{"id": "pre", "duration": 10, "fixation": True}, {"id": "watch", "duration": 20},
                   {"id": "post", "duration": 10, "fixation": True}],
        "after_trial": {"ratings": [], "wait": 1}, "analysis": {"baseline": "pre"}})
    pf = tmp_path / "demo.yaml"
    p.save(pf)
    folder = run_simulated(str(pf), tmp_path / "data", seed=1, participant="P001")
    s, results, _ = analyze_session(folder)  # reloads the protocol from the session folder
    pairs = summaries(results, s.protocol)
    sm = pairs[0][1]
    stills = sm.strips["video"]
    assert len(stills) == 5 and stills[0][0] == 10.0 and stills[-1][1] == 30.0  # 20 s of video after 10 s
    assert stills[0][2].ndim == 3
    assert len(sm.blinks["video"]) == 3  # one array of blink times per trial
    fig = plots.timecourse_figure(pairs)
    assert len(fig.axes) == 4  # film strip, blink raster, with removal, without removal
    assert shutil.which("true") is None or (folder / "results" / "timecourse.png").exists()
