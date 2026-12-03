import csv
from pathlib import Path

import pytest

from hpc.build_c05_population_registry import build_registry
from hpc.finalize_c05_input import finalize


def test_registry_rejects_incomplete_country_set(tmp_path: Path):
    summary = tmp_path / "summary.csv"
    with summary.open("w", newline="") as target:
        writer = csv.DictWriter(
            target,
            fieldnames=(
                "country_folder",
                "iso3",
                "admin_level",
                "status",
                "output_sha256",
            ),
        )
        writer.writeheader()
        writer.writerow(
            {
                "country_folder": "Benin",
                "iso3": "BEN",
                "admin_level": 2,
                "status": "PASS",
                "output_sha256": "abc",
            }
        )
    with pytest.raises(ValueError, match="49/49"):
        build_registry(summary, tmp_path, tmp_path)


def test_finalizer_reports_missing_partition_without_false_pass(tmp_path: Path):
    registry = tmp_path / "registry.csv"
    with registry.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=("iso3",))
        writer.writeheader()
        for index in range(49):
            writer.writerow({"iso3": f"A{index:02d}"})
    result = finalize(registry, tmp_path / "results")
    assert result["status"] == "FAIL"
    assert result["expected_country_count"] == 49
    assert result["completed_country_count"] == 0
    assert len(result["failures"]) == 49


def test_sample_verifier_checks_true_nearest_facility(tmp_path: Path):
    pytest.importorskip("pyarrow")
    pytest.importorskip("pyproj")
    import pandas as pd
    from hpc.verify_c05_facility_distance_sample import verify

    pixels = tmp_path / "pixels.parquet"
    pd.DataFrame(
        {
            "lon": [0.0, 1.0, 2.0],
            "lat": [0.0, 0.0, 0.0],
            "inside_country": [True, True, False],
            "nearest_facility_km_pilot": [0.0, 0.0, float("nan")],
        }
    ).to_parquet(pixels)
    facilities = tmp_path / "facilities.csv"
    facilities.write_text("fid,country,lon,lat\n1,Tiny,0,0\n2,Tiny,1,0\n")
    result = verify(pixels, facilities, "Tiny", sample_size=3)
    assert result["status"] == "PASS"
    assert result["inside_sample_pixels"] == 2
    assert result["max_abs_error_km"] == 0.0
