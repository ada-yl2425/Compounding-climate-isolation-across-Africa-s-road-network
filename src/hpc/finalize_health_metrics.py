"""Verify every country and explicitly distinguish country means from pooled TGR."""

from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
import numpy as np


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def finalize(registry, result_root, scope_path=None):
    import pandas as pd
    from hpc.run_health_metrics_partition import weighted_quantile

    with registry.open(newline="") as source:
        rows = list(csv.DictReader(source))
    expected = [row["country_folder"] for row in rows]
    scope = None
    if scope_path:
        from hpc.analysis_scope import load_scope, validate_countries

        scope = load_scope(scope_path)
        validate_countries(expected, scope)
    elif len(expected) != 49 or len(set(expected)) != 49:
        raise ValueError("expected 49 unique countries")
    country_tables, failures, outputs = [], [], []
    for country in expected:
        folder = result_root / f"country={country}"
        try:
            meta_path = folder / "health_metadata.json"
            metadata = json.loads(meta_path.read_text())
            if (
                metadata["country"] != country
                or metadata["status"] != "COMPUTED_REQUIRES_OUTPUT_REVIEW"
            ):
                raise ValueError("country/status mismatch")
            for filename, expected_hash in metadata["output_sha256"].items():
                if sha256(folder / filename) != expected_hash:
                    raise ValueError(f"output hash mismatch {filename}")
            table = pd.read_csv(folder / "health_summary.csv")
            keys = {(int(r.snap_km), r.sample) for r in table.itertuples()}
            if (
                len(table) != 6
                or keys
                != {(t, s) for t in (25, 50, 100) for s in ("own", "common_25km")}
                or set(table.country) != {country}
            ):
                raise ValueError("missing/duplicate country sensitivity rows")
            country_tables.append(table)
            outputs.append(
                {
                    "country": country,
                    "metadata_sha256": sha256(meta_path),
                    "files": metadata["output_sha256"],
                }
            )
        except (OSError, ValueError, KeyError) as exc:
            failures.append({"country": country, "error": str(exc)})
    result = {
        "status": "FAIL" if failures else "PASS_COMPUTED_REQUIRES_SCIENTIFIC_REVIEW",
        "expected_countries": len(expected),
        "completed_countries": len(outputs),
        "failures": failures,
        "outputs": outputs,
        "included_countries": expected,
        "deferred_countries": scope["deferred_countries"] if scope else [],
    }
    if scope:
        result["scope_id"] = scope["scope_id"]
        result["scope_sha256"] = sha256(scope_path)
    if failures:
        return result
    combined = pd.concat(country_tables, ignore_index=True)
    combined.to_csv(result_root / "health_country_summary.csv", index=False)
    aggregates = []
    for (threshold, sample), table in combined.groupby(
        ["snap_km", "sample"], sort=True
    ):
        for metric in table.select_dtypes(include="number").columns:
            if metric in {"snap_km", "facilities_total", "facilities_retained"}:
                continue
            values = table[metric].to_numpy(dtype=float)
            valid = np.isfinite(values)
            total_denom = metric.endswith("_lower_bound_total") or metric.endswith(
                "_upper_bound_total"
            )
            weights = table[
                "total_country_population" if total_denom else "included_population"
            ].to_numpy(dtype=float)
            weighted_valid = valid & (weights > 0)
            aggregates.append(
                {
                    "snap_km": threshold,
                    "sample": sample,
                    "metric": metric,
                    "statistical_target": "mean_of_country_statistics_not_pooled_nodes",
                    "country_count": len(table),
                    "defined_country_count": int(valid.sum()),
                    "undefined_countries": ";".join(table.loc[~valid, "country"]),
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
                    "population_weight_denominator": (
                        "total_country_population"
                        if total_denom
                        else "included_population"
                    ),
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
                }
            )
    pd.DataFrame(aggregates).to_csv(
        result_root / "health_crosscountry_statistics.csv", index=False
    )
    pooled = []
    for threshold in (25, 50, 100):
        for sample in ("own", "common_25km"):
            deltas, populations = [], []
            for country in expected:
                population_column = (
                    f"population_{threshold if sample == 'own' else 25}km"
                )
                t0col, t1col = f"t_normal_{threshold}km_h", f"t_extreme_{threshold}km_h"
                table = pd.read_parquet(
                    result_root / f"country={country}" / "node_accessibility.parquet",
                    columns=[population_column, t0col, t1col],
                )
                keep = (
                    (table[population_column] > 0)
                    & np.isfinite(table[t0col])
                    & np.isfinite(table[t1col])
                )
                deltas.append(
                    (table.loc[keep, t1col] - table.loc[keep, t0col]).to_numpy()
                )
                populations.append(table.loc[keep, population_column].to_numpy())
            delta, population = np.concatenate(deltas), np.concatenate(populations)
            for weighting, weights in (
                ("population", population),
                ("positive_population_node_equal", np.ones(len(delta))),
            ):
                p50, p90 = weighted_quantile(delta, weights, 0.5), weighted_quantile(
                    delta, weights, 0.9
                )
                pooled.append(
                    {
                        "snap_km": threshold,
                        "sample": sample,
                        "statistical_target": f"pooled_{len(expected)}_country_node_delta_distribution",
                        "weighting": weighting,
                        "country_count": len(expected),
                        "node_count": len(delta),
                        "paired_population": float(population.sum()),
                        "p50_delta_h": p50,
                        "p90_delta_h": p90,
                        "tgr": p90 / p50 if p50 > 0 else None,
                        "zero_denominator": not (p50 > 0),
                    }
                )
    pd.DataFrame(pooled).to_csv(result_root / "health_pooled_node_tgr.csv", index=False)
    result["aggregate_outputs_sha256"] = {
        name: sha256(result_root / name)
        for name in (
            "health_country_summary.csv",
            "health_crosscountry_statistics.csv",
            "health_pooled_node_tgr.csv",
        )
    }
    result["interpretation"] = (
        "Country equal/population-weight means and pooled node TGR are different statistical targets; coverage total values are bounds, not observed coverage. Undefined country statistics retain explicit counts/names."
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--result-root", type=Path, required=True)
    parser.add_argument("--scope", type=Path)
    args = parser.parse_args()
    result = finalize(args.registry, args.result_root, args.scope)
    (
        args.result_root / f"health_{result['expected_countries']}country_manifest.json"
    ).write_text(json.dumps(result, indent=2) + "\n")
    print(
        f"HEALTH_FINALIZER {result['status']} countries={result['completed_countries']}/{result['expected_countries']}"
    )
    if result["status"] == "FAIL":
        raise SystemExit(1)
