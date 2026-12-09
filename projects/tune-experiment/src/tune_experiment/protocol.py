"""Experiment protocol: what one trial looks like, which conditions exist, how
often each repeats and in what order. Stored as a YAML file that can be edited
by hand or from the GUI (see protocols/*.yaml for annotated examples).
"""
from __future__ import annotations

import copy
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

ORDERS = {
    "block_random": "ブロックごとにランダム（各ブロックに全条件が1回ずつ）",
    "random": "完全ランダム",
    "fixed": "固定順で交互（A, B, C, A, B, C …）",
    "sequential": "条件ごとにまとめて（A×n → B×n …）",
}


ARTIFACT_MODELS = ("blink_direct", "blink_residual", "eogemg_direct", "eogemg_residual")


class ProtocolError(ValueError):
    pass


@dataclass
class Condition:
    id: str
    label: str
    # optional per-phase instruction overrides: {phase_id: text}
    instructions: dict[str, str] = field(default_factory=dict)
    # optional stimulus per phase: {phase_id: video or audio file}
    media: dict[str, str] = field(default_factory=dict)


@dataclass
class Phase:
    id: str
    label: str
    duration: float  # seconds
    instruction: str = ""
    beep: bool = True  # sound cue when the phase starts
    media: str = ""  # video / audio played in this phase for every condition ({id}, {label} are replaced)
    media_loop: bool = False  # repeat the file until the phase ends
    # show only a fixation cross on the participant screen (no instruction text, no countdown)
    fixation: bool = False
    # moments worth marking in the figures, e.g. the event in a video: [[seconds into the phase, label], …]
    markers: list[list] = field(default_factory=list)


@dataclass
class Rating:
    id: str
    question: str
    type: str = "vas"  # vas (0–100 slider) | likert
    points: int = 7  # likert only
    min_label: str = ""
    max_label: str = ""


@dataclass
class AfterTrial:
    ratings: list[Rating] = field(default_factory=list)
    wait: str | float = "key"  # "key" = wait for 次へ, or seconds
    message: str = "準備ができたら「次へ」を押してください"


@dataclass
class Analysis:
    baseline: str | None = None  # phase id used as baseline (default: first phase)
    freq_min: float = 1.0
    freq_max: float = 40.0
    bands: dict[str, list[float]] = field(default_factory=lambda: {
        "delta": [1.0, 4.0], "theta": [4.0, 8.0], "alpha": [8.0, 13.0], "beta": [13.0, 30.0]})
    focus_band: str = "alpha"  # the band drawn as a time course
    blink_removal: bool = True
    # which network removes artifacts (see processing/blink.py): blink_direct | blink_residual |
    # eogemg_direct | eogemg_residual
    artifact_model: str = "blink_direct"
    notch: list[float] = field(default_factory=lambda: [50.0, 60.0])
    reject_k: float = 8.0  # 1-s segments above median + k·MAD (baseline phase) are excluded; 0 = off


@dataclass
class Protocol:
    name: str
    conditions: list[Condition]
    phases: list[Phase]
    repetitions: int = 10
    order: str = "block_random"
    max_repeat: int | None = 2  # random order: at most this many identical conditions in a row
    seed: int | None = None
    description: str = ""
    after_trial: AfterTrial = field(default_factory=AfterTrial)
    analysis: Analysis = field(default_factory=Analysis)
    sounds: bool = True
    source: str | None = None  # file it was loaded from

    # -- derived ----------------------------------------------------------
    @property
    def baseline_phase(self) -> str:
        return self.analysis.baseline or self.phases[0].id

    @property
    def trial_seconds(self) -> float:
        return sum(p.duration for p in self.phases)

    @property
    def n_trials(self) -> int:
        return self.repetitions * len(self.conditions)

    def condition(self, cid: str) -> Condition:
        for c in self.conditions:
            if c.id == cid:
                return c
        raise KeyError(cid)

    def phase(self, pid: str) -> Phase:
        for p in self.phases:
            if p.id == pid:
                return p
        raise KeyError(pid)

    def instruction(self, phase: Phase, condition: Condition | None) -> str:
        text = phase.instruction
        if condition is not None:
            text = condition.instructions.get(phase.id, text)
            text = text.replace("{label}", condition.label).replace("{id}", condition.id)
        return text

    def media_for(self, phase: Phase, condition: Condition | None) -> Path | None:
        """File to play in this phase for this condition (the condition's own
        entry wins over the phase's). Relative paths are relative to the
        protocol file's folder."""
        text = phase.media
        if condition is not None:
            text = condition.media.get(phase.id, text)
            text = text.replace("{label}", condition.label).replace("{id}", condition.id)
        if not text:
            return None
        path = Path(text).expanduser()
        if not path.is_absolute() and self.source:
            path = Path(self.source).parent / path
        return path

    def marker_times(self) -> list[tuple[float, str]]:
        """Markers on the trial's planned timeline: [(seconds from trial start, label)]."""
        out, off = [], 0.0
        for ph in self.phases:
            out += [(off + float(t), str(label)) for t, label in ph.markers]
            off += ph.duration
        return out

    def media_files(self) -> list[tuple[Condition, Phase, Path]]:
        out = []
        for c in self.conditions:
            for ph in self.phases:
                f = self.media_for(ph, c)
                if f is not None:
                    out.append((c, ph, f))
        return out

    # -- schedule ---------------------------------------------------------
    def schedule(self, seed: int | None = None) -> tuple[list[str], int]:
        """Condition id for every trial, and the seed used (saved for reproducibility)."""
        if seed is None:
            seed = self.seed if self.seed is not None else random.SystemRandom().randrange(2**31)
        rng = random.Random(seed)
        ids = [c.id for c in self.conditions]
        n = self.repetitions
        if self.order == "fixed":
            order = ids * n
        elif self.order == "sequential":
            order = [c for c in ids for _ in range(n)]
        elif self.order == "block_random":
            order = []
            for _ in range(n):
                block = ids[:]
                rng.shuffle(block)
                # avoid the same condition across a block boundary when possible
                if order and len(block) > 1 and block[0] == order[-1]:
                    block[0], block[-1] = block[-1], block[0]
                order += block
        elif self.order == "random":
            order = _shuffle_max_run(ids * n, self.max_repeat, rng)
        else:
            raise ProtocolError(f"order が不明です: {self.order}（{', '.join(ORDERS)} のどれか）")
        return order, seed

    # -- io ---------------------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("source", None)
        return d

    def save(self, path: str | Path) -> None:
        Path(path).write_text(dump_yaml(self.to_dict()), encoding="utf-8")


def _shuffle_max_run(items: list[str], max_run: int | None, rng: random.Random) -> list[str]:
    """Random order in which no condition appears more than max_run times in a row.

    Built one trial at a time, drawing among the conditions still allowed with
    weights proportional to how many of each remain (so the constraint rarely
    paints itself into a corner); restarts on a dead end.
    """
    if not max_run or max_run < 1:
        items = items[:]
        rng.shuffle(items)
        return items
    for _ in range(1000):
        left: dict[str, int] = {}
        for c in items:
            left[c] = left.get(c, 0) + 1
        out: list[str] = []
        while len(out) < len(items):
            run_c = out[-1] if out else None
            run = 0
            for c in reversed(out):
                if c != run_c:
                    break
                run += 1
            allowed = [c for c, k in left.items() if k > 0 and not (c == run_c and run >= max_run)]
            if not allowed:
                break
            c = rng.choices(allowed, weights=[left[a] for a in allowed])[0]
            out.append(c)
            left[c] -= 1
        if len(out) == len(items):
            return out
    raise ProtocolError(f"max_repeat={max_run} を満たす順序が見つかりません。値を大きくしてください")


def dump_yaml(d: dict) -> str:
    return yaml.safe_dump(d, allow_unicode=True, sort_keys=False, width=100)


def _req(d: dict, key: str, where: str):
    if key not in d or d[key] in (None, ""):
        raise ProtocolError(f"{where}: '{key}' がありません")
    return d[key]


def _markers(raw, duration: float, where: str) -> list[list]:
    out = []
    for m in raw or []:
        t, label = (m.get("t"), m.get("label", "")) if isinstance(m, dict) else (m[0], m[1] if len(m) > 1 else "")
        try:
            t = float(t)
        except (TypeError, ValueError):
            raise ProtocolError(f"{where}: markers の t は秒数にしてください") from None
        if not 0 <= t <= duration:
            raise ProtocolError(f"{where}: marker {t:g} 秒はフェーズの長さ（{duration:g} 秒）の外です")
        out.append([t, str(label)])
    return out


def from_dict(d: dict, source: str | None = None) -> Protocol:
    d = copy.deepcopy(d or {})
    where = source or "protocol"
    conds = []
    for i, c in enumerate(_req(d, "conditions", where)):
        if isinstance(c, str):
            c = {"id": c, "label": c}
        conds.append(Condition(id=str(_req(c, "id", f"conditions[{i}]")), label=str(c.get("label", c["id"])),
                               instructions=dict(c.get("instructions") or {}),
                               media={str(k): str(v) for k, v in (c.get("media") or {}).items()}))
    phases = []
    for i, p in enumerate(_req(d, "phases", where)):
        dur = float(_req(p, "duration", f"phases[{i}]"))
        if dur <= 0:
            raise ProtocolError(f"phases[{i}]: duration は正の秒数にしてください")
        phases.append(Phase(id=str(_req(p, "id", f"phases[{i}]")), label=str(p.get("label", p["id"])),
                            duration=dur, instruction=str(p.get("instruction", "")), beep=bool(p.get("beep", True)),
                            media=str(p.get("media") or ""), media_loop=bool(p.get("media_loop", False)),
                            markers=_markers(p.get("markers"), dur, f"phases[{i}]"),
                            fixation=bool(p.get("fixation", False))))
    for c in conds:
        for key in list(c.instructions) + list(c.media):
            if key not in [x.id for x in phases]:
                raise ProtocolError(f"条件 '{c.id}': '{key}' というフェーズはありません")
    for kind, items in (("conditions", conds), ("phases", phases)):
        ids = [x.id for x in items]
        if len(set(ids)) != len(ids):
            raise ProtocolError(f"{kind} の id が重複しています: {ids}")

    at = d.get("after_trial") or {}
    ratings = [Rating(id=str(_req(r, "id", f"after_trial.ratings[{i}]")), question=str(r.get("question", r["id"])),
                      type=str(r.get("type", "vas")), points=int(r.get("points", 7)),
                      min_label=str(r.get("min_label", "")), max_label=str(r.get("max_label", "")))
               for i, r in enumerate(at.get("ratings") or [])]
    for r in ratings:
        if r.type not in ("vas", "likert"):
            raise ProtocolError(f"rating '{r.id}': type は vas か likert です")
    wait = at.get("wait", "key")
    if wait != "key":
        wait = float(wait)
    after = AfterTrial(ratings=ratings, wait=wait, message=str(at.get("message", AfterTrial.message)))

    an = d.get("analysis") or {}
    defaults = Analysis()
    analysis = Analysis(
        baseline=an.get("baseline"),
        freq_min=float(an.get("freq_min", defaults.freq_min)),
        freq_max=float(an.get("freq_max", defaults.freq_max)),
        bands={k: [float(v[0]), float(v[1])] for k, v in (an.get("bands") or defaults.bands).items()},
        focus_band=str(an.get("focus_band", defaults.focus_band)),
        blink_removal=bool(an.get("blink_removal", True)),
        artifact_model=str(an.get("artifact_model", defaults.artifact_model)),
        notch=[float(x) for x in an.get("notch", defaults.notch) or []],
        reject_k=float(an.get("reject_k", defaults.reject_k)),
    )
    if analysis.baseline and analysis.baseline not in [p.id for p in phases]:
        raise ProtocolError(f"analysis.baseline '{analysis.baseline}' は phases にありません")
    if analysis.artifact_model not in ARTIFACT_MODELS:
        raise ProtocolError(f"analysis.artifact_model '{analysis.artifact_model}' は不明です"
                            f"（{', '.join(ARTIFACT_MODELS)} のどれか）")
    if analysis.focus_band not in analysis.bands:
        raise ProtocolError(f"analysis.focus_band '{analysis.focus_band}' は bands にありません")

    order = str(d.get("order", "block_random"))
    if order not in ORDERS:
        raise ProtocolError(f"order が不明です: {order}（{', '.join(ORDERS)} のどれか）")
    reps = int(d.get("repetitions", 10))
    if reps < 1:
        raise ProtocolError("repetitions は 1 以上にしてください")
    mr = d.get("max_repeat", 2)
    return Protocol(
        name=str(d.get("name", "無題のプロトコル")), description=str(d.get("description", "")),
        conditions=conds, phases=phases, repetitions=reps, order=order,
        max_repeat=None if mr in (None, 0) else int(mr),
        seed=None if d.get("seed") is None else int(d["seed"]),
        after_trial=after, analysis=analysis, sounds=bool(d.get("sounds", True)), source=source,
    )


def load(path: str | Path) -> Protocol:
    path = Path(path)
    try:
        d = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ProtocolError(f"{path.name}: YAML の書式エラー: {e}") from e
    return from_dict(d, source=str(path))


def user_protocol_dir() -> Path:
    """Where protocols made in the app are kept; they are listed next to the built-in ones."""
    return Path.home() / "TUNE-experiment" / "protocols"


def user_protocols() -> list[Path]:
    d = user_protocol_dir()
    return sorted(d.glob("*.yaml")) + sorted(d.glob("*.yml")) if d.is_dir() else []


def blank_protocol() -> Protocol:
    """Starting point for a new protocol: one condition, rest → task → rest."""
    return from_dict({
        "name": "新しいプロトコル",
        "conditions": [{"id": "A", "label": "条件A"}],
        "repetitions": 5,
        "phases": [
            {"id": "pre", "label": "事前安静", "duration": 30, "instruction": "楽にしてください。"},
            {"id": "task", "label": "課題", "duration": 30, "instruction": "{label}を始めてください。"},
            {"id": "post", "label": "事後安静", "duration": 30, "instruction": "楽にしてください。"},
        ],
        "after_trial": {"ratings": [], "wait": "key"},
        "analysis": {"baseline": "pre"},
    })


def builtin_protocols() -> list[Path]:
    return sorted((Path(__file__).parent / "protocols").glob("*.yaml"))
