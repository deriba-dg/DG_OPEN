# Third-party notices

## Artifact-removal model weights

`projects/tune-experiment/src/tune_experiment/resources/models/*.npz` (blink_direct, blink_residual,
eogemg_direct, eogemg_residual) are trained weights of 1-D U-Net models,
converted to NumPy format. They are covered by this repository's MIT License
(see `LICENSE`).

The models are a prototype under development: the bundled weights are an older
version, and a revised version is in preparation. See `models/artifact-removal/`.

The models were trained on the EEGdenoiseNet benchmark dataset (MIT License):

> Zhang, H., Zhao, M., Wei, C., Mantini, D., Li, Z., & Liu, Q. (2021).
> EEGdenoiseNet: A benchmark dataset for deep learning solutions of EEG denoising.
> *Journal of Neural Engineering*, 18(5), 056057.

## Dependencies

These libraries are installed by `pip` from their own distributions; none of
their code is included in this repository.

| Library | License |
|---|---|
| NumPy, SciPy | BSD-3-Clause |
| Matplotlib | Matplotlib License (PSF-based, BSD-compatible) |
| PyYAML | MIT |
| bleak | MIT |
| pyqtgraph | MIT |
| PySide6 (Qt for Python) | LGPL-3.0 (or commercial) |
| imageio-ffmpeg | BSD-2-Clause; it downloads an FFmpeg executable, which is under its own (L)GPL license |
| MNE-Python (optional) | BSD-3-Clause |

## Example media

No video or audio files are included. `projects/tune-experiment/examples/video_comparison/README.md`
names two files on Wikimedia Commons, with their licenses, that a user can
download for the bundled example protocols.
