from collections import Counter

import pytest

from tune_experiment import protocol as P


def food():
    return P.load(P.builtin_protocols()[0])


def test_builtin_protocols_load():
    for f in P.builtin_protocols():
        p = P.load(f)
        assert p.phases and p.conditions


@pytest.mark.parametrize("order", list(P.ORDERS))
def test_schedule_counts(order):
    p = food()
    p.order = order
    sched, _ = p.schedule(seed=3)
    assert len(sched) == p.n_trials
    assert Counter(sched) == {c.id: p.repetitions for c in p.conditions}


def test_block_random_blocks_contain_each_condition():
    p = food()
    sched, _ = p.schedule(seed=5)
    k = len(p.conditions)
    for i in range(0, len(sched), k):
        assert sorted(sched[i:i + k]) == sorted(c.id for c in p.conditions)


def test_random_respects_max_repeat():
    p = food()
    p.order, p.max_repeat = "random", 1
    for seed in range(20):
        sched, _ = p.schedule(seed=seed)
        assert all(a != b for a, b in zip(sched, sched[1:]))


def test_seed_reproducible_and_recorded():
    p = food()
    a, s1 = p.schedule(seed=42)
    b, s2 = p.schedule(seed=42)
    assert a == b and s1 == s2 == 42
    _, s3 = p.schedule()
    assert isinstance(s3, int)


def test_instruction_substitution_and_override():
    p = food()
    during = p.phase("during")
    assert p.instruction(during, p.condition("A")).startswith("食品Aを")
    assert p.instruction(during, p.condition("none")).startswith("水を")


def test_validation_messages():
    with pytest.raises(P.ProtocolError, match="duration"):
        P.from_dict({"conditions": ["A"], "phases": [{"id": "x", "duration": 0}]})
    with pytest.raises(P.ProtocolError, match="重複"):
        P.from_dict({"conditions": ["A", "A"], "phases": [{"id": "x", "duration": 1}]})
    with pytest.raises(P.ProtocolError, match="order"):
        P.from_dict({"conditions": ["A"], "phases": [{"id": "x", "duration": 1}], "order": "zigzag"})


def test_roundtrip(tmp_path):
    p = food()
    p.save(tmp_path / "x.yaml")
    q = P.load(tmp_path / "x.yaml")
    assert q.to_dict() == p.to_dict()


def test_media_per_condition_and_per_phase(tmp_path):
    d = {"conditions": [{"id": "A", "label": "映像A", "media": {"watch": "clips/A.mp4"}}, {"id": "B", "label": "映像B"}],
         "phases": [{"id": "pre", "duration": 5}, {"id": "watch", "duration": 5, "media": "{id}.mp3", "media_loop": True}]}
    p = P.from_dict(d, source=str(tmp_path / "protocol.yaml"))
    watch, pre = p.phase("watch"), p.phase("pre")
    assert p.media_for(watch, p.condition("A")) == tmp_path / "clips" / "A.mp4"  # condition entry wins
    assert p.media_for(watch, p.condition("B")) == tmp_path / "B.mp3"  # phase default with {id}
    assert p.media_for(pre, p.condition("A")) is None
    assert len(p.media_files()) == 2 and watch.media_loop
    assert P.from_dict(p.to_dict()).to_dict() == p.to_dict()
    with pytest.raises(P.ProtocolError, match="フェーズ"):
        P.from_dict({"conditions": [{"id": "A", "media": {"nope": "x.mp4"}}], "phases": [{"id": "pre", "duration": 1}]})


def test_example_protocols_load():
    from pathlib import Path
    for f in (Path(__file__).resolve().parents[1] / "examples").rglob("*.yaml"):
        assert P.load(f).media_files()


def test_fixation_phases_and_blank_template():
    d = {"conditions": [{"id": "video", "label": "映像", "media": {"watch": "clip.mp4"}}], "repetitions": 3,
         "phases": [{"id": "pre", "duration": 10, "fixation": True, "beep": False},
                    {"id": "watch", "duration": 20, "beep": False},
                    {"id": "post", "duration": 10, "fixation": True, "beep": False}],
         "after_trial": {"ratings": [{"id": "liking", "type": "likert", "points": 7}], "wait": "key"}}
    p = P.from_dict(d)
    assert [(ph.id, ph.fixation, ph.beep) for ph in p.phases] == [("pre", True, False), ("watch", False, False),
                                                                    ("post", True, False)]
    assert p.n_trials == 3 and P.from_dict(p.to_dict()).to_dict() == p.to_dict()
    b = P.blank_protocol()
    assert len(b.phases) == 3 and b.n_trials == 5
