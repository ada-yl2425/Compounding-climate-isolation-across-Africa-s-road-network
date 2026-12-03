"""Link already-verified cx3 GADM outputs into one C05 input directory."""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import csv
import hashlib
import json
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--standard-root", type=Path, required=True)
    parser.add_argument("--ghana-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    with args.registry.open(newline="") as source:
        rows = list(csv.DictReader(source))
    if len(rows) != 49:
        raise ValueError("registry must have 49 countries")
    outputs = []
    for row in rows:
        iso = row["iso3"]
        filename = f"gadm41_{iso}_{row['admin_level']}.gpkg"
        source_root = args.ghana_root if iso == "GHA" else args.standard_root
        original = source_root / iso / filename
        if not original.is_file():
            raise FileNotFoundError(original)
        if (
            original.stat().st_size != int(row["boundary_bytes"])
            or sha256_file(original) != row["boundary_sha256"]
        ):
            raise ValueError(f"GADM source mismatch: {iso}")
        target_dir = args.output_root / iso
        require_path(target_dir).mkdir(parents=True, exist_ok=True)
        target = target_dir / filename
        if target.is_symlink():
            if target.resolve() != original.resolve():
                raise ValueError(f"existing link target mismatch: {target}")
        elif target.exists():
            raise ValueError(f"existing non-symlink target: {target}")
        else:
            target.symlink_to(original)
        outputs.append(
            {
                "iso3": iso,
                "source": str(original),
                "target": str(target),
                "sha256": row["boundary_sha256"],
            }
        )
    result = {
        "status": "PASS",
        "countries": len(outputs),
        "outputs": outputs,
        "registry_sha256": sha256_file(args.registry),
    }
    args.manifest.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print("C05_BOUNDARY_LINKS_PASS countries=49")


if __name__ == "__main__":
    main()
