"""Combine independently computed country rows from the 44 and repaired-five runs.

This deliberately excludes cohort-pooled statistics and regional graph results.
The source tables are never modified.
"""

from __future__ import annotations

from recalc.paths import require_path

from recalc.validation import require

from recalc.paths import ARCHIVE_ROOT

import csv
import hashlib
import io
import json
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = ARCHIVE_ROOT
TABLES = ROOT / "06_统计检验与结果数据"
SOURCE44 = TABLES / "recalc_20261030_scope44"
SOURCE5 = TABLES / "recalc_20261030_five_repaired"
OUTPUT = TABLES / "recalc_20261030_scope49_country_rows"
ARCHIVE5 = (
    ROOT
    / "02_derived_checkpoints/reviewer_recalculation/20261030_five_repaired/archives/analysis5.tar.gz"
)
FIVE = {"Congo", "Gambia", "IvoryCoast", "Swaziland", "Tanzania"}
TABLE_MAP = {
    "country_network_metrics": "country_network_metrics",
    "country_route_summary": "country_route_summary",
    "coverage_population_unit_audit": "coverage_population_unit_audit",
    "district_network_metrics": "district_network_metrics",
    "facility_cluster_population_flows": "facility_cluster_population_flows",
    "facility_cluster_service_population": "facility_cluster_service_population",
    "figure3_unranked_data": "figure3_unranked_data",
    "health_18variant_country_metrics": "health_18variant_country_metrics",
    "health_baseline_group_eligibility": "health_baseline_group_eligibility",
    "health_country_summary": "health_country_summary",
    "health_legacy_baseline_groups": "health_legacy_baseline_groups",
    "health_population_spatial_comparison": "health_population_spatial_comparison",
    "health_quantile_and_group_denominator_ledger": "health_quantile_and_group_denominator_ledger",
    "iri_target_floor_10_12_14_sensitivity": "iri_floor_sensitivity",
    "road_12_step_independent_samples": "road_12_step_samples",
    "speed_independent_checks": "speed_independent_checks",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path: Path):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def write_csv(path: Path, fields, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def main():
    require_path(OUTPUT).mkdir(exist_ok=True)
    source_manifest = json.loads(
        (
            ROOT / "05_manifests/scope44_20261030/final_computation_manifest44.json"
        ).read_text()
    )
    five_return = json.loads(
        (
            ROOT / "05_manifests/five_repair_20261030/RETURN_VERIFIED_20261030.json"
        ).read_text()
    )
    if five_return["status"] != "ALL_FIVE_COUNTRY_RESULTS_RETURNED_VERIFIED":
        raise RuntimeError("Five-country return is not verified")
    require(
        (set(five_return["included_countries"]) == FIVE),
        ("Validation failed in merge_repaired_five_country_summaries.py:74"),
    )

    with tarfile.open(ARCHIVE5) as archive:
        partition = {}
        for country in sorted(FIVE):
            path = f"network/results/partitions/country={country}/layer=country/partition_manifest.json"
            partition[country] = json.load(archive.extractfile(path))
            require(
                (partition[country]["status"] == "PASS"),
                ("Validation failed in merge_repaired_five_country_summaries.py:81"),
            )

    figure3_fields, figure3_rows = read_csv(SOURCE5 / "figure3_unranked_data_5.csv")
    figure3 = {(r["country"], r["snap_km"], r["sample"]): r for r in figure3_rows}
    require(
        (len(figure3) == len(figure3_rows)),
        ("Validation failed in merge_repaired_five_country_summaries.py:85"),
    )
    records = {}
    combined = {}
    for name44, name5 in TABLE_MAP.items():
        old = SOURCE44 / f"{name44}_44.csv"
        new = SOURCE5 / f"{name5}_5.csv"
        if sha256(old) != source_manifest["csv_sha256"][old.name]:
            raise RuntimeError(f"44-country source hash changed: {old}")
        fields44, rows44 = read_csv(old)
        fields5, rows5 = read_csv(new)
        countries44 = {row["country"] for row in rows44}
        countries5 = {row["country"] for row in rows5}
        if len(countries44) != 44 or countries5 != FIVE or countries44 & countries5:
            raise RuntimeError(f"Country cohort mismatch: {name44}")
        if "scope" in fields5 and {r["scope"] for r in rows5} != {
            "terrain_repaired_five_20261030"
        }:
            raise RuntimeError(f"Five-country scope mismatch: {name5}")

        missing = [field for field in fields44 if field not in fields5]
        if name44 == "country_network_metrics":
            for row in rows5:
                metadata = partition[row["country"]]
                for field in (
                    "n_physical_roads",
                    "n_nodes",
                    "n_cities",
                    "n_explicit_terrain_exclusions",
                ):
                    row[field] = str(metadata[field])
                row["scope"] = "terrain_repaired_five_20261030"
        elif name44 == "country_route_summary":
            for row in rows5:
                row["scope"] = "terrain_repaired_five_20261030"
        elif name44 == "district_network_metrics":
            for row in rows5:
                row["scope"] = "terrain_repaired_five_20261030"
                denominator = float(row["mean_physical_speed_reduction_pct"] or "nan")
                numerator = float(row["efficiency_loss_pct"] or "nan")
                row["efficiency_amplification_ratio"] = (
                    str(numerator / denominator) if denominator > 0 else ""
                )
        elif name44 == "health_quantile_and_group_denominator_ledger":
            for row in rows5:
                source = figure3[(row["country"], row["snap_km"], row["sample"])]
                for field in missing:
                    if field not in figure3_fields:
                        raise RuntimeError(f"Missing ledger field: {field}")
                    row[field] = source[field]

        fields = (
            fields44
            + [field for field in fields5 if field not in fields44]
            + ["source_cohort"]
        )
        for row in rows44:
            row["source_cohort"] = "44"
        for row in rows5:
            row["source_cohort"] = "repaired_5"
        outrows = rows44 + rows5
        target = OUTPUT / f"{name44}_49.csv"
        write_csv(target, fields, outrows)
        check_fields, check_rows = read_csv(target)
        require(
            (check_fields == fields and len(check_rows) == len(outrows)),
            ("Validation failed in merge_repaired_five_country_summaries.py:135"),
        )
        require(
            ({r["country"] for r in check_rows} == countries44 | FIVE),
            ("Validation failed in merge_repaired_five_country_summaries.py:136"),
        )
        combined[name44] = outrows
        unfilled = {
            field: sum(not row.get(field) for row in rows5)
            for field in fields44
            if field not in fields5
        }
        records[target.name] = {
            "rows_44": len(rows44),
            "rows_repaired_5": len(rows5),
            "rows_49": len(outrows),
            "sha256": sha256(target),
            "source44": old.name,
            "source44_sha256": sha256(old),
            "source5": new.name,
            "source5_sha256": sha256(new),
            "missing_five_values_by_44_column": {
                k: v for k, v in unfilled.items() if v
            },
        }

    for level, source_name in (
        ("country", "country_network_metrics"),
        ("district", "district_network_metrics"),
    ):
        old = SOURCE44 / f"figure2_efficiency_{level}_44.csv"
        fields, old_rows = read_csv(old)
        new_rows = []
        for row in combined[source_name]:
            if row["source_cohort"] != "repaired_5":
                continue
            derived = {field: row.get(field, "") for field in fields}
            derived["loss_denominator"] = "normal-condition efficiency E0"
            derived["loss_unit"] = (
                "percentage points relative to baseline efficiency;100*(E0-E1)/E0"
            )
            new_rows.append(derived)
        target = OUTPUT / f"figure2_efficiency_{level}_49.csv"
        write_csv(
            target,
            fields + ["source_cohort"],
            [dict(row, source_cohort="44") for row in old_rows]
            + [dict(row, source_cohort="repaired_5") for row in new_rows],
        )
        records[target.name] = {
            "rows_44": len(old_rows),
            "rows_repaired_5": len(new_rows),
            "rows_49": len(old_rows) + len(new_rows),
            "sha256": sha256(target),
            "source44": old.name,
            "source44_sha256": sha256(old),
            "five_derivation": source_name
            + "_5.csv; identical figure-2 fields and definitions",
        }

    # The five percolation curves exist as archived Parquet partitions, while the
    # 44-country cohort already has a flattened CSV. Preserve their identical
    # columns and the originating cohort of each row.
    import pyarrow.parquet as parquet

    old = SOURCE44 / "district_percolation_curves_44.csv"
    if sha256(old) != source_manifest["csv_sha256"][old.name]:
        raise RuntimeError("44-country percolation source hash changed")
    fields, old_rows = read_csv(old)
    new_rows = []
    with tarfile.open(ARCHIVE5) as archive:
        for country in sorted(FIVE):
            member = archive.extractfile(
                f"local/results/{country}/percolation_curves.parquet"
            )
            table = parquet.read_table(io.BytesIO(member.read()))
            for row in table.to_pylist():
                new_rows.append(
                    {
                        **row,
                        "country": country,
                        "scope": "terrain_repaired_five_20261030",
                    }
                )
    if len({r["district_gid"] for r in new_rows}) != len(
        combined["district_network_metrics"]
    ) - len(
        [r for r in combined["district_network_metrics"] if r["source_cohort"] == "44"]
    ):
        raise RuntimeError("Five-country percolation district count mismatch")
    target = OUTPUT / "district_percolation_curves_49.csv"
    write_csv(
        target,
        fields + ["source_cohort"],
        [dict(row, source_cohort="44") for row in old_rows]
        + [dict(row, source_cohort="repaired_5") for row in new_rows],
    )
    records[target.name] = {
        "rows_44": len(old_rows),
        "rows_repaired_5": len(new_rows),
        "rows_49": len(old_rows) + len(new_rows),
        "sha256": sha256(target),
        "source44": old.name,
        "source44_sha256": sha256(old),
        "five_derivation": "Five verified percolation_curves.parquet partitions in analysis5.tar.gz",
    }

    old = SOURCE44 / "district_skipped_44.csv"
    if sha256(old) != source_manifest["csv_sha256"][old.name]:
        raise RuntimeError("44-country skipped-district source hash changed")
    fields, old_rows = read_csv(old)
    new_rows = []
    with tarfile.open(ARCHIVE5) as archive:
        for country in sorted(FIVE):
            member = archive.extractfile(
                f"local/results/{country}/skipped_districts.csv"
            )
            contents = member.read().decode()
            if not contents.strip():
                continue
            for row in csv.DictReader(io.StringIO(contents)):
                new_rows.append(
                    {
                        **row,
                        "country": country,
                        "scope": "terrain_repaired_five_20261030",
                        "terrain_coverage_gate": "",
                    }
                )
    target = OUTPUT / "district_skipped_49.csv"
    write_csv(
        target,
        fields + ["source_cohort"],
        [dict(row, source_cohort="44") for row in old_rows]
        + [dict(row, source_cohort="repaired_5") for row in new_rows],
    )
    records[target.name] = {
        "rows_44": len(old_rows),
        "rows_repaired_5": len(new_rows),
        "rows_49": len(old_rows) + len(new_rows),
        "sha256": sha256(target),
        "source44": old.name,
        "source44_sha256": sha256(old),
        "five_derivation": "Five verified skipped_districts.csv members in analysis5.tar.gz",
    }

    report = {
        "status": "PASS_COUNTRY_AND_DISTRICT_ROW_UNION_ONLY",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "countries": 49,
        "source_cohorts": [
            "review_recalculation_44_20261030",
            "terrain_repaired_five_20261030",
        ],
        "output_tables": records,
        "excluded_from_row_union": [
            "health_crosscountry_statistics",
            "health_pooled_node_tgr",
            "regional topology/OD",
            "global NI/CV ranking",
            "future global rank stability",
            "global restoration and intervention selections",
        ],
        "interpretation": "These are 49-country row collections, not recomputed 49-country pooled statistics. Blank values are not imputed.",
        "original_sources_preserved": True,
    }
    (OUTPUT / "merge_manifest_49.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(
        json.dumps(
            {
                "output": str(OUTPUT),
                "tables": len(records),
                "total_rows": sum(x["rows_49"] for x in records.values()),
                "missing_fields": {
                    k: v["missing_five_values_by_44_column"]
                    for k, v in records.items()
                    if v.get("missing_five_values_by_44_column")
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
