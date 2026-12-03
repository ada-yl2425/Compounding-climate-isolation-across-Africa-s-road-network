"""Materialize the audited 16-file climate set into eight production scenarios."""

import argparse
import json
import hashlib
from pathlib import Path


def build(root):
    scenarios = []
    for model, rcp, start, end in [
        ("MPI-M-MPI-ESM-LR", "rcp45", 2011, 2020),
        *[
            (m, "rcp45", y, y + 9)
            for m in ("MPI-M-MPI-ESM-LR", "MIROC-MIROC5")
            for y in (2041, 2061, 2081)
        ],
        ("MPI-M-MPI-ESM-LR", "rcp85", 2081, 2090),
    ]:
        suffix = f"AFR-44_{model}_{rcp}_r1i1p1_SMHI-RCA4_v1_mon_{start}01-{end}12.nc"
        label = "baseline" if start == 2011 else f"{model}_{rcp}_{start}_{end}"
        scenarios.append(
            {
                "label": label,
                "model": model,
                "rcp": rcp,
                "start_year": start,
                "end_year": end,
                "pr": str(root / f"pr_{suffix}"),
                "mrso": str(root / f"mrso_{suffix}"),
            }
        )
    return {"scenarios": scenarios}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        for item in json.loads(args.audit.read_text())["files"]:
            source = args.root / item["file"]
            if hashlib.sha256(source.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError(f"Climate transfer hash mismatch: {source}")
    args.output.write_text(json.dumps(build(args.root), indent=2) + "\n")
