"""Independently verify 49 input-only C05 partitions and freeze manifest."""

from __future__ import annotations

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


def finalize(registry: Path, result_root: Path) -> dict:
    with registry.open(newline="") as source:
        rows = list(csv.DictReader(source))
    if len(rows) != 49 or len({r["iso3"] for r in rows}) != 49:
        raise ValueError("registry does not have 49 distinct countries")
    outputs = []
    failures = []
    for row in rows:
        iso = row["iso3"]
        folder = result_root / f"country={iso}"
        gate_path = folder / f"{iso}_input_preprocess_gate.json"
        qc_path = folder / f"{iso}_population_denominator_preprocess_qc.json"
        sample_path = folder / f"{iso}_facility_distance_sample_qc.json"
        parquet_path = folder / f"{iso}_population_facility_distance_preprocess.parquet"
        try:
            gate = json.loads(gate_path.read_text())
            qc = json.loads(qc_path.read_text())
            sample = json.loads(sample_path.read_text())
            if (
                gate["status"] != "PASS_INPUT_ONLY_NOT_SCIENTIFIC_RELEASE"
                or sample["status"] != "PASS"
            ):
                raise ValueError("per-country gate or sample status failed")
            if gate["iso3"] != iso or qc["iso3"] != iso:
                raise ValueError("ISO mismatch")
            if gate["source_registry_sha256"] != sha256_file(registry):
                raise ValueError("registry hash mismatch")
            for expected, path in (
                (gate["population_qc_sha256"], qc_path),
                (gate["distance_sample_qc_sha256"], sample_path),
                (gate["pixel_parquet_sha256"], parquet_path),
            ):
                if sha256_file(path) != expected:
                    raise ValueError(f"file hash mismatch: {path.name}")
            if qc["positive_pixels"] != qc["inside_pixels"] + qc["outside_pixels"]:
                raise ValueError("pixel conservation failed")
            if abs(
                qc["population_positive_tif"]
                - qc["population_inside_country_center"]
                - qc["population_outside_country_center"]
            ) > max(1e-4, 1e-10 * qc["population_positive_tif"]):
                raise ValueError("population conservation failed")
            outputs.append(
                {
                    "iso3": iso,
                    "status": "PASS",
                    "pixel_rows": qc["positive_pixels"],
                    "population_positive_tif": qc["population_positive_tif"],
                    "population_inside_country_center": qc[
                        "population_inside_country_center"
                    ],
                    "facility_count": qc["facility_count"],
                    "distance_sample_max_error_km": sample["max_abs_error_km"],
                    "parquet_bytes": parquet_path.stat().st_size,
                    "parquet_sha256": gate["pixel_parquet_sha256"],
                    "gate_sha256": sha256_file(gate_path),
                }
            )
        except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
            failures.append({"iso3": iso, "error": str(exc)})
    return {
        "status": (
            "PASS_INPUT_ONLY_NOT_SCIENTIFIC_RELEASE"
            if not failures and len(outputs) == 49
            else "FAIL"
        ),
        "expected_country_count": 49,
        "completed_country_count": len(outputs),
        "registry_sha256": sha256_file(registry),
        "total_positive_population_tif": sum(
            o["population_positive_tif"] for o in outputs
        ),
        "total_inside_country_center_population": sum(
            o["population_inside_country_center"] for o in outputs
        ),
        "total_parquet_bytes": sum(o["parquet_bytes"] for o in outputs),
        "outputs": outputs,
        "failures": failures,
        "warning": "Population and nearest facility *straight-line* distances only; no road-network travel time or coverage metric.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--result-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = finalize(args.registry, args.result_root)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(
        f"C05_INPUT_FINALIZE {result['status']} countries={result['completed_country_count']}/49"
    )
    if result["status"] == "FAIL":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
