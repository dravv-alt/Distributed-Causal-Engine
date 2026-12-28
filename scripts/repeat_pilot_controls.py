"""Exercise pilot capacity twice using time-shifted synthetic controls only."""

import argparse
from pathlib import Path

from dce_foundation.benchmark import pilot
from dce_foundation.benchmark.synthetic import catalog


def repeat(root):
    root.mkdir(mode=0o700)
    source = root / "source"
    source.mkdir()
    data, files = catalog(12)
    for key, payload in files.items():
        pilot.write_once(source / f"{key}.parquet", payload)
    pilot.write_once(source / "catalog.json", pilot.canonical(data))
    first, second = root / "first", root / "second"
    for run in (first, second):
        pilot.prepare(source, run)
        pilot.predict_all(run)
        pilot.score(run)
        receipt = pilot.audit(source, run)
        if receipt["external"] or receipt["cases"] != 30:
            raise ValueError("expected 30 synthetic controls")
        print(receipt, flush=True)
    for name in ("predictions.json", "scores.json"):
        if (first / name).read_bytes() != (second / name).read_bytes():
            raise ValueError(f"repeat mismatch in {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    repeat(parser.parse_args().new_directory)
