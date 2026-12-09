"""Export the artifact-removal PyTorch checkpoints to the .npz files in
src/tune_experiment/resources/models/, plus a reference vector for the tests.

All four share one architecture (compact 1-D U-Net, 24 channels, kernel 9,
pooling 4; 2 s @ 256 Hz, σ-standardised input). Needs torch.

usage: python tools/export_models.py /path/to/training-repository
"""
import sys
from pathlib import Path

import numpy as np
import torch

repo = Path(sys.argv[1])
here = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo / "blink_cleaner"))
from blink_cleaner import _UNet1DCompact  # noqa: E402

SOURCES = {
    "blink_residual": "blink_cleaner/residual_unet_v2.pt",
    "blink_direct": "models/direct_clean_unet_v2.pt",
    "eogemg_residual": "outputs/runs/residual_unet_v2_eogemg/best_model.pt",
    "eogemg_direct": "outputs/runs/direct_clean_unet_v2_eogemg/best_model.pt",
}
out = here / "src" / "tune_experiment" / "resources" / "models"
out.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(0)
t = np.arange(512) / 256
x = np.sin(2 * np.pi * 10 * t) + 0.3 * rng.standard_normal(512)
x[200:280] += 6 * np.hanning(80)  # blink-like bump
x[380:480] += 1.5 * rng.standard_normal(100)  # muscle-like burst
x = ((x - x.mean()) / x.std()).astype(np.float32)
ref = {"input": x}
for name, rel in SOURCES.items():
    state = torch.load(repo / rel, map_location="cpu")
    if isinstance(state, dict) and "model" in state:
        state = state["model"]
    model = _UNet1DCompact(channels=24, kernel_size=9, pool_factor=4)
    model.load_state_dict(state)
    model.eval()
    np.savez_compressed(out / f"{name}.npz", **{k: v.numpy().astype(np.float32) for k, v in model.state_dict().items()})
    with torch.no_grad():
        ref[name] = model(torch.from_numpy(x)[None, None])[0, 0].numpy()
    print(f"{name}: {rel}")
np.savez_compressed(here / "tests" / "data" / "model_testvec.npz", **ref)
