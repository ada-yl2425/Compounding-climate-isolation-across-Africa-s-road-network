"""Recompute country-statistic aggregates for the repaired 49-country cohort."""

from __future__ import annotations

from recalc.paths import ARCHIVE_ROOT

import hashlib
import json

import numpy as np
import pandas as pd

ROOT = ARCHIVE_ROOT / "06_统计检验与结果数据"
DIR44 = ROOT / "recalc_20261030_scope44"
DIR49 = ROOT / "recalc_20261030_scope49_country_rows"


def aggregate(table: pd.DataFrame, scope: str) -> pd.DataFrame:
    rows = []
    for (threshold, sample), group in table.groupby(["snap_km", "sample"], sort=True):
        for metric in group.select_dtypes(include="number").columns:
            if metric in {"snap_km", "facilities_total", "facilities_retained"}:
                continue
            values = group[metric].to_numpy(dtype=float)
            valid = np.isfinite(values)
            total_denominator = metric.endswith(
                "_lower_bound_total"
            ) or metric.endswith("_upper_bound_total")
            weight_column = (
                "total_country_population"
                if total_denominator
                else "included_population"
            )
            weights = group[weight_column].to_numpy(dtype=float)
            weighted_valid = valid & (weights > 0)
            rows.append(
                {
                    "snap_km": threshold,
                    "sample": sample,
                    "metric": metric,
                    "statistical_target": "mean_of_country_statistics_not_pooled_nodes",
                    "country_count": len(group),
                    "defined_country_count": int(valid.sum()),
                    "undefined_countries": ";".join(group.loc[~valid, "country"]),
                    "country_equal_weight_mean": (
                        float(values[valid].mean()) if valid.any() else None
                    ),
                    "country_population_weight_mean": (
                        float(
                            np.average(
                                values[weighted_valid], weights=weights[weighted_valid]
                            )
                        )
                        if weighted_valid.any()
                        else None
                    ),
                    "population_weight_denominator": weight_column,
                    "sum_if_extensive_count": (
                        float(values[valid].sum())
                        if metric.startswith(
                            ("covered_population_", "unreachable_population_")
                        )
                        or metric
                        in {
                            "included_population",
                            "total_country_population",
                            "paired_reachable_population",
                        }
                        else None
                    ),
                    "scope": scope,
                }
            )
    return pd.DataFrame(rows)


def check_against_44(computed: pd.DataFrame, archived: pd.DataFrame):
    keys = ["snap_km", "sample", "metric"]
    merged = computed.merge(
        archived, on=keys, suffixes=("_recomputed", "_archived"), validate="one_to_one"
    )
    if len(merged) != len(archived) or len(computed) != len(archived):
        raise RuntimeError("44-country aggregate row count mismatch")
    for column in [
        "country_count",
        "defined_country_count",
        "undefined_countries",
        "statistical_target",
        "population_weight_denominator",
    ]:
        a = merged[column + "_recomputed"].fillna("").astype(str)
        b = merged[column + "_archived"].fillna("").astype(str)
        if not a.equals(b):
            raise RuntimeError("44-country aggregate text mismatch: " + column)
    for column in [
        "country_equal_weight_mean",
        "country_population_weight_mean",
        "sum_if_extensive_count",
    ]:
        a = merged[column + "_recomputed"].to_numpy(dtype=float)
        b = merged[column + "_archived"].to_numpy(dtype=float)
        if not np.allclose(a, b, rtol=1e-10, atol=1e-8, equal_nan=True):
            raise RuntimeError("44-country aggregate numeric mismatch: " + column)


def main():
    old = pd.read_csv(DIR44 / "health_country_summary_44.csv")
    old_aggregate = pd.read_csv(DIR44 / "health_crosscountry_statistics_44.csv")
    check_against_44(aggregate(old, "review_recalculation_44_20261030"), old_aggregate)

    source = DIR49 / "health_country_summary_49.csv"
    table = pd.read_csv(source)
    if len(table) != 294 or table.country.nunique() != 49:
        raise RuntimeError("Expected 49 countries times 6 health rows")
    result = aggregate(table, "review_recalculation_49_20261030")
    if len(result) != len(old_aggregate) or set(result.country_count) != {49}:
        raise RuntimeError("49-country aggregate shape mismatch")
    output = DIR49 / "health_crosscountry_statistics_49.csv"
    result.to_csv(output, index=False)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    manifest_path = DIR49 / "merge_manifest_49.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["output_tables"][output.name] = {
        "rows_49": len(result),
        "sha256": digest,
        "source49": source.name,
        "method": "Recomputed country equal-weight and population-weight means; 44-country replication gate PASS",
    }
    manifest["excluded_from_row_union"] = [
        x
        for x in manifest["excluded_from_row_union"]
        if x != "health_crosscountry_statistics"
    ]
    manifest["interpretation"] = (
        "Country and district row tables contain all 49 countries. Health country-statistic aggregates were recomputed for 49 countries. Pooled node TGR and regional/global network metrics remain uncomputed."
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {
                "status": "PASS",
                "rows": len(result),
                "countries": 49,
                "output": str(output),
                "sha256": digest,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
