"""Country terrain and climate-speed production shard; stable source-row IDs."""

from __future__ import annotations

from recalc.paths import require_path
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
import xarray as xr
from hpc.terrain_attributes import build_attributes, sha256
from preprocessing.compute_road_speed import (
    precipitation_flux_to_monthly_mm,
    build_kdtree,
    road_to_cell,
)
from preprocessing.future_road_speed import validate_monthly_coverage


def speed_vectors(precip_m, curvature, slope_deg):
    target = np.maximum(
        21.4 + 0.97 * curvature - 7.64 * np.tan(np.radians(slope_deg)) * 100 * precip_m,
        12.0,
    )
    decay = np.exp(
        -0.001 * (0.461 + 0.0174 * 42 + 0.0114 * 8 - 0.0287 * 50 * precip_m) / 12
    )
    iri = np.full(len(target), 6.0)
    for _ in range(12):
        iri = target - decay * (target - iri)
    velocity = np.interp(
        np.clip(iri, 6, 20),
        [6, 8, 10, 12, 14, 16, 18, 20],
        [106, 80, 64, 53, 46, 40, 35, 32],
    )
    return iri, velocity


def calculate(terrain, pr_file, soil_file, start, end):
    years = list(range(start, end + 1))
    with xr.open_dataset(pr_file, engine="h5netcdf") as ds:
        p = precipitation_flux_to_monthly_mm(ds)
        p = p.sel(time=p.time.dt.year.isin(years)).load()
    with xr.open_dataset(soil_file, engine="h5netcdf") as ds:
        m = ds.mrso.sel(time=ds.time.dt.year.isin(years)).load()
    validate_monthly_coverage(p, years, "pr")
    validate_monthly_coverage(m, years, "mrso")
    pt, ps = build_kdtree(p)
    mt, ms = build_kdtree(m)
    pi = road_to_cell(terrain.center_lon.values, terrain.center_lat.values, pt, ps)
    mi = road_to_cell(terrain.center_lon.values, terrain.center_lat.values, mt, ms)
    # Reduce 120-month grids before lookup: memory is independent of road count.
    mean_p = np.mean(p.values, axis=0)[pi] / 1000
    high_p = np.percentile(p.values, 95, axis=0)[pi] / 1000
    p75 = np.percentile(m.values, 75, axis=0)
    p95 = np.percentile(m.values, 95, axis=0)
    normal_pass = np.mean(m.values <= p75[None, :, :], axis=0)[mi]
    ratio = np.where(p95 > p75, p75 / np.maximum(p95, 1e-6), 1.0)[mi]
    extreme_pass = normal_pass * ratio
    result = terrain.copy()
    for label, rain, passing in (
        ("normal", mean_p, normal_pass),
        ("extreme", high_p, extreme_pass),
    ):
        iri, velocity = speed_vectors(
            rain, terrain.curvature_deg_km.values, terrain.slope_deg.values
        )
        result[f"IRI_{label}"] = iri
        result[f"passable_rate_{label}"] = passing
        result[f"V_{label}"] = velocity * passing
    numeric = result.select_dtypes(include="number")
    if (
        not np.isfinite(numeric.values).all()
        or (result[["V_normal", "V_extreme"]] <= 0).any().any()
    ):
        raise ValueError(
            "Nonfinite or nonpositive road speed; no zero substitution permitted"
        )
    return result


def terrain_input_hashes(shp, raster, raster_manifest):
    paths = [Path(shp).with_suffix(ext) for ext in (".shp", ".dbf", ".shx", ".prj")]
    paths += [
        Path(raster),
        Path(raster_manifest),
        Path(build_attributes.__code__.co_filename),
    ]
    return {str(path): sha256(path) for path in paths}


def climate_input_hashes(scenario, terrain_path):
    return {
        "pr": sha256(Path(scenario["pr"])),
        "mrso": sha256(Path(scenario["mrso"])),
        "terrain": sha256(terrain_path),
        "speed_source": sha256(Path(__file__)),
        "climate_loader": sha256(
            Path(precipitation_flux_to_monthly_mm.__code__.co_filename)
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("shp", "raster", "raster-manifest", "climate-registry", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--country", required=True)
    args = parser.parse_args()
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    terrain_path = args.output / "terrain.parquet"
    qc_path = args.output / "terrain_qc.json"
    terrain_inputs = terrain_input_hashes(args.shp, args.raster, args.raster_manifest)
    terrain_qc = (
        json.loads(qc_path.read_text())
        if terrain_path.exists() and qc_path.exists()
        else None
    )
    if terrain_qc is not None:
        from hpc.terrain_attributes import ALGORITHM_VERSION

        if (
            terrain_qc.get("input_sha256") != terrain_inputs
            or terrain_qc["algorithm_version"] != ALGORITHM_VERSION
            or terrain_qc["output_sha256"] != sha256(terrain_path)
            or terrain_qc["source_shp_sha256"] != sha256(args.shp)
        ):
            terrain_qc = None
    if terrain_qc is None:
        terrain_qc = build_attributes(
            args.shp,
            args.country,
            args.raster,
            terrain_path,
            qc_path,
            manifest_path=args.raster_manifest,
            engineering=False,
        )
    terrain_qc["input_sha256"] = terrain_inputs
    qc_path.write_text(json.dumps(terrain_qc, indent=2) + "\n")
    terrain = pd.read_parquet(terrain_path)
    products = []
    for scenario in json.loads(args.climate_registry.read_text())["scenarios"]:
        print(f"SPEED {args.country} scenario={scenario['label']} start", flush=True)
        folder = args.output / scenario["label"]
        inputs = climate_input_hashes(scenario, terrain_path)
        existing_qc = folder / "qc.json"
        if existing_qc.exists():
            candidate = json.loads(existing_qc.read_text())
            if (
                candidate.get("input_sha256") == inputs
                and candidate["status"] == "PASS"
                and candidate["scenario"] == scenario
                and candidate["terrain_sha256"] == sha256(terrain_path)
                and Path(candidate["parquet"]).exists()
                and Path(candidate["csv"]).exists()
                and candidate["sha256"] == sha256(Path(candidate["parquet"]))
                and candidate["csv_sha256"] == sha256(Path(candidate["csv"]))
            ):
                products.append(candidate)
                print(
                    f"SPEED {args.country} scenario={scenario['label']} checkpoint_verified",
                    flush=True,
                )
                continue
        result = calculate(
            terrain,
            Path(scenario["pr"]),
            Path(scenario["mrso"]),
            scenario["start_year"],
            scenario["end_year"],
        )
        require_path(folder).mkdir(exist_ok=True)
        target = folder / "speed.parquet"
        result.to_parquet(target, index=False, compression="zstd")
        # Compatibility artifact for existing graph consumers, with identical IDs.
        csv = folder / f"{args.country}_road_speed.csv"
        result.to_csv(csv, index=False)
        qc = {
            "input_sha256": inputs,
            "status": "PASS",
            "country": args.country,
            "scenario": scenario,
            "rows": len(result),
            "parquet": str(target),
            "sha256": sha256(target),
            "csv": str(csv),
            "csv_sha256": sha256(csv),
            "terrain_sha256": sha256(terrain_path),
            "passability_count": 1,
            "dt_year": 1 / 12,
            "iterations": 12,
        }
        (folder / "qc.json").write_text(json.dumps(qc, indent=2) + "\n")
        products.append(qc)
        print(
            f"SPEED {args.country} scenario={scenario['label']} PASS rows={len(result)}",
            flush=True,
        )
    (args.output / "manifest.json").write_text(
        json.dumps(
            {
                "status": "PASS",
                "country": args.country,
                "terrain_excluded_rows": terrain_qc["terrain_excluded_rows"],
                "excluded_terrain_roads_csv": terrain_qc["excluded_terrain_roads_csv"],
                "excluded_terrain_roads_sha256": terrain_qc[
                    "excluded_terrain_roads_sha256"
                ],
                "products": products,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
