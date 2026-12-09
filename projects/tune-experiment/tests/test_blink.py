from pathlib import Path

import numpy as np

from tune_experiment.processing.blink import MODELS, BlinkModel, blink_artifact, detect_blinks


def test_all_models_match_their_pytorch_reference():
    tv = np.load(Path(__file__).parent / "data" / "model_testvec.npz")
    for name in MODELS:
        y = BlinkModel(name).forward(tv["input"][None])[0]
        assert np.max(np.abs(y - tv[name])) < 1e-4, name


def test_direct_and_residual_models_agree_on_what_a_blink_is():
    fs = 500
    rng = np.random.default_rng(5)
    t = np.arange(20 * fs) / fs
    eeg = 8 * np.sin(2 * np.pi * 10 * t) + 3 * rng.standard_normal(t.size)
    x = eeg.copy()
    w = int(0.35 * fs)
    onsets = [3, 8, 12.5, 17]
    for o in onsets:
        i = int(o * fs)
        x[i:i + w] += 180 * np.sin(np.pi * np.arange(w) / w) ** 2
    for name in MODELS:
        art = blink_artifact(x, fs, name)
        resid = x - art - eeg
        assert max(np.max(np.abs(resid[int(o * fs):int(o * fs) + w])) for o in onsets) < 0.5 * 180, name
        assert len(detect_blinks(art, fs)) == len(onsets), name


def test_removes_blinks_and_counts_them():
    fs = 500
    rng = np.random.default_rng(1)
    t = np.arange(20 * fs) / fs
    eeg = 8 * np.sin(2 * np.pi * 10 * t) + 3 * rng.standard_normal(t.size)
    x = eeg.copy()
    onsets = [3, 8, 12.5, 17]
    w = int(0.35 * fs)
    for o in onsets:
        i = int(o * fs)
        x[i:i + w] += 180 * np.sin(np.pi * np.arange(w) / w) ** 2
    art = blink_artifact(x, fs)
    resid = x - art - eeg
    for o in onsets:
        i = int(o * fs)
        assert np.max(np.abs(resid[i:i + w])) < 0.5 * 180  # most of each blink is gone
    found = detect_blinks(art, fs)
    assert len(found) == len(onsets)
    assert np.allclose(found, np.array(onsets) + 0.175, atol=0.15)


def test_online_cleaner_removes_blinks_from_a_stream():
    from tune_experiment.processing.blink import OnlineBlinkCleaner

    fs = 500
    rng = np.random.default_rng(2)
    t = np.arange(12 * fs) / fs
    eeg = 8 * np.sin(2 * np.pi * 10 * t) + 3 * rng.standard_normal(t.size)
    x = eeg.copy()
    w = int(0.35 * fs)
    for o in (4, 7.3, 10):
        i = int(o * fs)
        x[i:i + w] += 180 * np.sin(np.pi * np.arange(w) / w) ** 2
    oc = OnlineBlinkCleaner(fs)
    out = np.concatenate([oc.push(x[i:i + 20]) for i in range(0, len(x), 20)])  # 40 ms packets
    # output = input delayed: its k-th sample is input sample k + (2 s − 2 hops)
    start = int(2 * fs) - 2 * oc.hop
    ref = eeg[start:start + len(out)]
    resid = out - ref
    assert len(out) > 9 * fs
    assert np.max(np.abs(resid - np.median(resid))) < 0.5 * 180  # blinks mostly gone, no steps at chunk joins
    assert np.max(np.abs(np.diff(out))) < 40


def test_online_refined_output_matches_offline_quality():
    from tune_experiment.processing.blink import OnlineBlinkCleaner

    fs = 500
    rng = np.random.default_rng(3)
    t = np.arange(30 * fs) / fs
    eeg = 8 * np.sin(2 * np.pi * 10 * t) + 3 * rng.standard_normal(t.size)
    x = eeg.copy()
    w = int(0.35 * fs)
    onsets = np.arange(4, 27, 3.7)
    for o in onsets:
        i = int(o * fs)
        x[i:i + w] += 200 * np.sin(np.pi * np.arange(w) / w) ** 2
    oc = OnlineBlinkCleaner(fs)
    quick, fine = zip(*[oc.push_both(x[i:i + 20]) for i in range(0, len(x), 20)])
    quick, fine = np.concatenate(quick), np.concatenate(fine)
    offline = x - blink_artifact(x, fs)

    def worst(sig, delay):  # largest leftover inside the blinks
        return max(np.max(np.abs((sig[int(o * fs) - delay:int(o * fs) - delay + w]) - eeg[int(o * fs):int(o * fs) + w]))
                   for o in onsets)

    assert oc.refined_delay < oc.provisional_delay  # refined samples are older
    assert worst(fine, oc.refined_delay) < worst(quick, oc.provisional_delay)  # and better
    assert worst(fine, oc.refined_delay) < 1.25 * worst(offline, 0)  # about as good as offline
