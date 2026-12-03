"""Isolated, dependency-driven rerun for the five repaired terrain countries.

All products belong to RUN_ROOT. Shared historical inputs are read only. PBS
dependencies release each country's downstream jobs independently. Cross-country
graphs, rankings and intervention choices remain deferred.
"""

from __future__ import annotations

from recalc.paths import require_path

from recalc.validation import require

from recalc.paths import HPC_ROOT

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import traceback
import zipfile

COUNTRIES = ["Congo", "Gambia", "IvoryCoast", "Swaziland", "Tanzania"]
SHARED = HPC_ROOT
QC_ROOT = SHARED / "road-speed-align49-7d691fa-20261027-223045/results/admin_units"
C05 = SHARED / "c05-input49-20261028"
FACILITIES = (
    SHARED
    / "c05-dji-input-pilot-20261028/inputs/health_facilities_from_legacy_gpkg.csv"
)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write(path, value):
    path = Path(path)
    require_path(path.parent).mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


def rows(path):
    with Path(path).open(newline="") as stream:
        return list(csv.DictReader(stream))


def entry(root, country):
    return next(
        r for r in rows(root / "config/registry.csv") if r["speed_country"] == country
    )


def invoke(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True)


def preflight(root):
    from hpc.analysis_scope import load_scope, validate_countries
    from hpc.terrain_attributes import validate_raster_manifest

    # Import through the actual batch environment to catch ABI/dependency errors.
    import hpc.network_batch, hpc.local_network_batch, hpc.audit_health_country  # noqa: F401

    scope = load_scope(root / "config/scope5.json")
    registry = rows(root / "config/registry.csv")
    validate_countries([r["speed_country"] for r in registry], scope)
    require(
        (set(scope["included_countries"]) == set(COUNTRIES)),
        ("Validation failed in five_country_pipeline.py:74"),
    )
    validate_raster_manifest(
        root / "inputs/raster_manifest.json",
        root / "inputs/africa_slope_1km.tif",
        engineering=False,
    )
    inventory = []

    def record(path, expected=None):
        path = Path(path)
        require((path.is_file() and path.stat().st_size > 0), (path))
        actual = sha(path)
        if expected:
            require((actual == expected), ((str(path), actual, expected)))
        inventory.append(
            {"path": str(path), "bytes": path.stat().st_size, "sha256": actual}
        )

    climate_hashes = {
        r["file"]: r["sha256"]
        for r in json.loads(
            (root / "config/climate_input_gate_2026-10-28.json").read_text()
        )["files"]
    }
    climate = json.loads((root / "config/climate_registry.json").read_text())[
        "scenarios"
    ]
    require((len(climate) == 8), ("Validation failed in five_country_pipeline.py:88"))
    for path in sorted({s[k] for s in climate for k in ("pr", "mrso")}):
        record(path, climate_hashes[Path(path).name])
    c05_rows = {
        r["country_folder"]: r for r in rows(C05 / "inputs/c05_input_registry.csv")
    }
    with (root / "config/c05_registry5.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(next(iter(c05_rows.values()))))
        writer.writeheader()
        writer.writerows(c05_rows[c] for c in COUNTRIES)
    shutil.copy2(root / "config/registry.csv", root / "speed/registry.csv")
    shutil.copy2(
        root / "config/climate_registry.json", root / "speed/climate_registry.json"
    )
    source_qc = {}
    for r in registry:
        country, archive = r["speed_country"], r["archive_country"]
        qc_path = QC_ROOT / archive / "road_speed_alignment_qc.json"
        qc = json.loads(qc_path.read_text())
        source_qc[country] = {
            "historical_status": qc["status"],
            "geometry_rejection": "new terrain eligibility explicitly excludes invalid source geometry",
        }
        shp = Path(qc["source_shapefile"])
        for ext in (".shp", ".dbf", ".shx", ".prj"):
            record(
                shp.with_suffix(ext),
                qc.get("source_shapefile_sha256") if ext == ".shp" else None,
            )
        record(qc_path)
        cr = c05_rows[country]
        record(
            C05
            / "inputs/boundaries"
            / cr["iso3"]
            / f"gadm41_{cr['iso3']}_{cr['admin_level']}.gpkg",
            cr["boundary_sha256"],
        )
        pop_dir = C05 / "results" / ("country=" + cr["iso3"])
        gate = pop_dir / f"{cr['iso3']}_input_preprocess_gate.json"
        gate_data = json.loads(gate.read_text())
        require(
            (gate_data["status"] == "PASS_INPUT_ONLY_NOT_SCIENTIFIC_RELEASE"),
            (gate_data),
        )
        record(
            pop_dir / f"{cr['iso3']}_population_facility_distance_preprocess.parquet",
            gate_data["pixel_parquet_sha256"],
        )
        require(
            (sha(FACILITIES) == gate_data["facilities_sha256"]),
            ("Validation failed in five_country_pipeline.py:115"),
        )
        record(gate)
    record(FACILITIES)
    record(root / "inputs/country_layer.zip")
    with zipfile.ZipFile(root / "inputs/country_layer.zip") as archive:
        require(
            (
                all(
                    f"country_layer/{c}_city_nodes.csv" in archive.namelist()
                    for c in COUNTRIES
                )
            ),
            ("Validation failed in five_country_pipeline.py:120"),
        )
    record(root / "inputs/africa_slope_1km.tif")
    write(
        root / "input_inventory.json",
        {
            "status": "PASS",
            "checked_at": now(),
            "scope": scope,
            "files": inventory,
            "historical_source_identity_audits": source_qc,
        },
    )


def run_stage(root, stage, country=None, scenario=None):
    if stage == "preflight":
        return preflight(root)
    require(
        (json.loads((root / "status/preflight.json").read_text())["status"] == "PASS"),
        ("Validation failed in five_country_pipeline.py:128"),
    )
    version = json.loads((root / "code_snapshot.json").read_text())["snapshot_sha256"]
    if country:
        require(
            (country in COUNTRIES),
            ("Validation failed in five_country_pipeline.py:131"),
        )
        r = entry(root, country)
        index = int(r["array_index"])
    if stage == "speed":
        qc = json.loads(
            (
                QC_ROOT / r["archive_country"] / "road_speed_alignment_qc.json"
            ).read_text()
        )
        invoke(
            "-m",
            "hpc.run_speed_country",
            "--shp",
            qc["source_shapefile"],
            "--country",
            country,
            "--raster",
            root / "inputs/africa_slope_1km.tif",
            "--raster-manifest",
            root / "inputs/raster_manifest.json",
            "--climate-registry",
            root / "config/climate_registry.json",
            "--output",
            root / "speed/results/countries" / r["archive_country"],
        )
        qc = json.loads(
            (
                root
                / "speed/results/countries"
                / r["archive_country"]
                / "terrain_qc.json"
            ).read_text()
        )
        # Small unresolved gaps may be explicitly excluded; reject another broad hole.
        require(
            (
                qc["terrain_excluded_rows"]
                / (qc["eligible_rows"] + qc["terrain_excluded_rows"])
                < 0.01
            ),
            (qc),
        )
    elif stage == "network":
        invoke(
            "-m",
            "hpc.network_batch",
            "prepare",
            "--index",
            index,
            "--source-qc-root",
            QC_ROOT,
            "--registry",
            root / "config/full_registry.csv",
            "--speed-root",
            root / "speed/results/countries",
            "--scenario",
            "baseline",
            "--country-nodes-zip",
            root / "inputs/country_layer.zip",
            "--output-root",
            root / "network/results/partitions",
            "--code-commit",
            version,
        )
    elif stage == "local":
        invoke(
            "-m",
            "hpc.local_network_batch",
            "--index",
            index,
            "--registry",
            root / "config/full_registry.csv",
            "--boundary-registry",
            C05 / "inputs/c05_input_registry.csv",
            "--boundary-root",
            C05 / "inputs/boundaries",
            "--source-qc-root",
            QC_ROOT,
            "--speed-root",
            root / "speed/results/countries",
            "--output-root",
            root / "local/results",
            "--code-commit",
            version,
        )
    elif stage == "health":
        cr = next(
            r
            for r in rows(C05 / "inputs/c05_input_registry.csv")
            if r["country_folder"] == country
        )
        invoke(
            root / "code/src/hpc/run_health_country.py",
            "--registry",
            C05 / "inputs/c05_input_registry.csv",
            "--index",
            cr["array_index"],
            "--network-root",
            root / "network/results/partitions",
            "--population-root",
            C05 / "results",
            "--facilities",
            FACILITIES,
            "--output-root",
            root / "health/results",
        )
    elif stage == "health_audit":
        invoke(
            "-m",
            "hpc.audit_health_country",
            "--scope",
            root / "config/scope5.json",
            "--country",
            country,
            "--health-root",
            root / "health/results",
            "--network-root",
            root / "network/results/partitions",
            "--output",
            root / "audits/health" / country,
        )
    elif stage == "speed_audit":
        invoke(
            "-m",
            "hpc.audit_speed_cohort",
            "--scope",
            root / "config/scope5.json",
            "--registry",
            root / "config/registry.csv",
            "--climate-registry",
            root / "config/climate_registry.json",
            "--speed-root",
            root / "speed/results/countries",
            "--climate-hashes",
            root / "config/climate_input_gate_2026-10-28.json",
            "--scenario-index",
            scenario,
            "--output",
            root / "audits/speed" / f"task_{scenario}",
        )
    elif stage == "compare":
        invoke(
            "-m",
            "hpc.compare_speed_legacy_cohort",
            "--scope",
            root / "config/scope5.json",
            "--registry",
            root / "config/registry.csv",
            "--speed-root",
            root / "speed/results/countries",
            "--legacy-zip",
            SHARED / "shared_inputs/legacy_speed_ref/road_speed_cordex.zip",
            "--output",
            root / "audits/legacy_speed_comparison",
        )
    elif stage in ("pack_speed", "pack_analysis"):
        package(root, stage[5:])
    else:
        raise ValueError(stage)


def package(root, category):
    import pandas as pd

    status = {
        p.stem: json.loads(p.read_text()) for p in (root / "status").glob("*.json")
    }
    required = (
        [f"speed_{c}" for c in COUNTRIES]
        + [f"speed_audit_{i}" for i in range(8)]
        + ["compare"]
        if category == "speed"
        else [
            f"{s}_{c}" for c in COUNTRIES for s in ("network", "local", "health_audit")
        ]
    )
    require(
        (all(status.get(k, {}).get("status") == "PASS" for k in required)), (required)
    )
    if category == "speed":
        invoke(
            "-m",
            "hpc.finalize_speed_batch",
            "--run-root",
            root / "speed",
            "--scope",
            root / "config/scope5.json",
        )
    else:
        invoke(
            "-m",
            "hpc.local_network_finalize",
            "--registry",
            root / "config/registry.csv",
            "--root",
            root / "local/results",
            "--scope",
            root / "config/scope5.json",
        )
        invoke(
            "-m",
            "hpc.finalize_health_metrics",
            "--registry",
            root / "config/c05_registry5.csv",
            "--result-root",
            root / "health/results",
            "--scope",
            root / "config/scope5.json",
        )
    # Merge only independent country/scenario tables. No 44/49-country pooled result.
    summary = root / "summaries" / category
    require_path(summary).mkdir(parents=True, exist_ok=True)
    groups = {}
    audit_dir = root / "audits" / ("speed" if category == "speed" else "health")
    for p in audit_dir.glob("*/*.csv"):
        groups.setdefault(p.name, []).append(p)
    for name, paths in groups.items():
        table = pd.concat([pd.read_csv(p) for p in sorted(paths)], ignore_index=True)
        table.to_csv(summary / (Path(name).stem + "_5.csv"), index=False)
    if category == "analysis":
        for name in ("health_crosscountry_statistics", "health_pooled_node_tgr"):
            shutil.copy2(
                root / "health/results" / (name + ".csv"), summary / (name + "_5.csv")
            )
        country_metrics, route_summaries, districts = [], [], []
        for country in COUNTRIES:
            part = (
                root
                / "network/results/partitions"
                / ("country=" + country)
                / "layer=country"
            )
            country_metrics.append(
                {
                    "country": country,
                    **json.loads((part / "network_metrics.json").read_text()),
                }
            )
            route_summaries.append(
                pd.read_csv(part / "route_summary.csv").assign(country=country)
            )
            districts.extend(
                json.loads(
                    (
                        root / "local/results" / country / "district_metrics.json"
                    ).read_text()
                )
            )
        pd.DataFrame(country_metrics).to_csv(
            summary / "country_network_metrics_5.csv", index=False
        )
        pd.concat(route_summaries, ignore_index=True).to_csv(
            summary / "country_route_summary_5.csv", index=False
        )
        pd.DataFrame(districts).to_csv(
            summary / "district_network_metrics_5.csv", index=False
        )
    dirs = (
        [
            root / "speed/results",
            root / "audits/speed",
            root / "audits/legacy_speed_comparison",
        ]
        if category == "speed"
        else [
            root / "network/results",
            root / "local/results",
            root / "health/results",
            root / "audits/health",
        ]
    )
    files = [
        p
        for d in [*dirs, summary, root / "config"]
        for p in d.rglob("*")
        if p.is_file() and not p.name.endswith(".tar.gz")
    ]
    files += [
        root / "input_inventory.json",
        root / "code_snapshot.json",
        root / "code_snapshot.tar.gz",
        root / "preflight_code_snapshot.tar.gz",
        root / "preflight_code_snapshot.json",
        root / "submitted_jobs.json",
        root / "inputs/raster_manifest.json",
        root / "inputs/terrain_repair_manifest.json",
    ]
    files += [root / "status" / (key + ".json") for key in required]
    # Retain original code/failed attempts when a corrected downstream stage resumes.
    files += (
        [p for p in (root / "attempts").rglob("*") if p.is_file()]
        if (root / "attempts").exists()
        else []
    )
    files += [
        root / name
        for name in (
            "code_snapshot_v1.tar.gz",
            "code_snapshot_v1.json",
            "rerun_revision2.json",
        )
        if (root / name).exists()
    ]
    members = {str(p.relative_to(root)): sha(p) for p in sorted(set(files))}
    archive = root / "archives" / f"{category}5.tar.gz"
    require_path(archive.parent).mkdir(exist_ok=True)
    inventory = root / "archives" / f"{category}5.inventory.json"
    write(
        inventory, {"scope": COUNTRIES, "category": category, "member_sha256": members}
    )
    temp = archive.with_suffix(".gz.partial")
    with tarfile.open(temp, "w:gz", compresslevel=3) as stream:
        for name in members:
            stream.add(root / name, arcname=name, recursive=False)
        stream.add(inventory, arcname="archive_inventory.json")
    temp.replace(archive)
    write(
        root / "archives" / f"{category}5.manifest.json",
        {
            "status": "PASS",
            "category": category,
            "countries": COUNTRIES,
            "created_at": now(),
            "archive": archive.name,
            "bytes": archive.stat().st_size,
            "sha256": sha(archive),
            "inventory_sha256": sha(inventory),
            "member_count": len(members) + 1,
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--country", choices=COUNTRIES)
    parser.add_argument("--scenario", type=int)
    args = parser.parse_args()
    key = "_".join(
        str(v) for v in (args.stage, args.country, args.scenario) if v is not None
    )
    target = args.root / "status" / (key + ".json")
    record = {
        "stage": args.stage,
        "country": args.country,
        "scenario": args.scenario,
        "status": "RUNNING",
        "started_at": now(),
        "pbs_job_id": os.environ.get("PBS_JOBID"),
        "host": os.environ.get("AFRICA_RUN_HOST_LABEL", "<RUN_HOST>"),
    }
    record["code_snapshot_sha256"] = json.loads(
        (args.root / "code_snapshot.json").read_text()
    )["snapshot_sha256"]
    write(target, record)
    try:
        run_stage(args.root, args.stage, args.country, args.scenario)
    except BaseException as exc:
        record.update(
            status="FAILED",
            finished_at=now(),
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        write(target, record)
        raise
    record.update(status="PASS", finished_at=now())
    write(target, record)
    print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
