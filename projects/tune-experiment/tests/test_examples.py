"""The small examples in <repo>/examples must keep running (with the simulated device)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
ENV = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "QT_QPA_PLATFORM": "offscreen"}


def run(args, cwd):
    return subprocess.run([sys.executable, *args], cwd=cwd, env=ENV, capture_output=True, text=True, timeout=120)


@pytest.mark.skipif(not EXAMPLES.is_dir(), reason="examples folder not present (package tested on its own)")
def test_examples_run_with_the_simulated_device(tmp_path):
    r = run([str(EXAMPLES / "01_read_stream.py"), "--demo", "--seconds", "4"], tmp_path)
    assert r.returncode == 0 and "α" in r.stdout, r.stderr
    r = run([str(EXAMPLES / "02_remove_blinks.py"), "--demo", "--out", "out.png"], tmp_path)
    assert r.returncode == 0 and (tmp_path / "out.png").exists(), r.stderr
    r = run([str(EXAMPLES / "03_live_plot.py"), "--demo", "--seconds", "3"], tmp_path)
    assert r.returncode == 0, r.stderr
    r = run(["-m", "py_compile", str(EXAMPLES / "04_raw_bleak.py")], tmp_path)
    assert r.returncode == 0, r.stderr
