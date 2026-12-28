"""Trusted inference worker with a single data channel and no inherited run context."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def predict(payload):
    # -I ignores the caller's PYTHONPATH, user site and working directory.
    # Prefer this exact checkout over any stale wheel installed alongside it.
    package_root = str(Path(__file__).resolve().parents[2])
    bootstrap = (
        f"import sys; sys.path.insert(0, {package_root!r}); "
        "from dce_foundation.benchmark.worker import main; main()"
    )
    with TemporaryDirectory() as scratch:
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-c", bootstrap],
            input=payload, cwd=scratch, capture_output=True, check=True, timeout=90,
            env={"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"},
        )
    return json.loads(completed.stdout)
