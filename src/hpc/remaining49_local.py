"""Small local summaries from the verified 49-country node input archive."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, io, tarfile
import numpy as np
import pandas as pd
from hpc.run_health_metrics_partition import weighted_quantile
from hpc.remaining49_pipeline import sha, write, now


def run(archive, cloud):
    out = cloud / "06_统计检验与结果数据/recalc_20261030_scope49_complete"
    require_path(out).mkdir(parents=True, exist_ok=True)
    rowdir = cloud / "06_统计检验与结果数据/recalc_20261030_scope49_country_rows"
    cluster = pd.read_csv(rowdir / "facility_cluster_service_population_49.csv")
    pooled = {(t, s): [] for t in [25, 50, 100] for s in ["own", "common_25km"]}
    fig = []
    countries = set()
    with tarfile.open(archive, "r|gz") as tar:
        for member in tar:
            if not member.isfile():
                continue
            c = Path(member.name).parts[0]
            require(
                (c not in countries), ("Validation failed in remaining49_local.py:17")
            )
            countries.add(c)
            n = pd.read_parquet(io.BytesIO(tar.extractfile(member).read()))
            for threshold, sample in pooled:
                t0 = n[f"t_normal_{threshold}km_h"].to_numpy()
                t1 = n[f"t_extreme_{threshold}km_h"].to_numpy()
                w = n[f'population_{threshold if sample=="own" else 25}km'].to_numpy()
                keep = (w > 0) & np.isfinite(t0) & np.isfinite(t1)
                delta = t1[keep] - t0[keep]
                weights = w[keep]
                pooled[(threshold, sample)].append((delta, weights))
                a = pd.DataFrame(
                    {
                        "facility_cluster_node": n.loc[
                            keep, f"baseline_facility_node_{threshold}km"
                        ].to_numpy(),
                        "population": weights,
                        "w0": weights * t0[keep],
                        "w1": weights * t1[keep],
                    }
                )
                a = a.groupby("facility_cluster_node", as_index=False).sum()
                a["country"] = c
                a["snap_km"] = threshold
                a["sample"] = sample
                a = a.rename(columns={"population": "paired_served_population"})
                a["population_weighted_normal_h"] = a.w0 / a.paired_served_population
                a["population_weighted_extreme_h"] = a.w1 / a.paired_served_population
                a["pw_delta_t_h"] = (
                    a.population_weighted_extreme_h - a.population_weighted_normal_h
                )
                a["pw_delta_t_minutes"] = 60 * a.pw_delta_t_h
                a["sum_population_times_delta_hours"] = a.w1 - a.w0
                a = a.merge(
                    n[["node", "lon", "lat"]],
                    left_on="facility_cluster_node",
                    right_on="node",
                    validate="one_to_one",
                ).drop(columns=["node", "w0", "w1"])
                meta = cluster.loc[
                    (cluster.country == c)
                    & (cluster.snap_km == threshold)
                    & (cluster["sample"] == sample)
                    & (cluster.phase == "normal"),
                    [
                        "facility_cluster_node",
                        "representative_fid",
                        "facilities_at_same_snapped_node",
                    ],
                ]
                a = meta.merge(
                    a, on="facility_cluster_node", how="left", validate="one_to_one"
                )
                a["country"] = c
                a["snap_km"] = threshold
                a["sample"] = sample
                for col in [
                    "paired_served_population",
                    "sum_population_times_delta_hours",
                ]:
                    a[col] = a[col].fillna(0.0)
                coordinates = n.set_index("node")
                for col in ["lon", "lat"]:
                    a[col] = a[col].fillna(
                        a.facility_cluster_node.map(coordinates[col])
                    )
                a["denominator"] = (
                    "paired finite population assigned once to baseline nearest-facility routing cluster"
                )
                a["interpretation"] = (
                    "fixed baseline catchment; each scenario time to own nearest facility; shared-node facilities counted once; zero-population clusters retain undefined mean"
                )
                a["scope"] = "review_recalculation_49_20261030"
                fig.append(a)
    require((len(countries) == 49), ("Validation failed in remaining49_local.py:36"))
    rows = []
    for (threshold, sample), chunks in pooled.items():
        d = np.concatenate([x[0] for x in chunks])
        w = np.concatenate([x[1] for x in chunks])
        for label, weight in [
            ("population", w),
            ("positive_population_node_equal", np.ones(len(d))),
        ]:
            p50, p90 = weighted_quantile(d, weight, 0.5), weighted_quantile(
                d, weight, 0.9
            )
            rows.append(
                {
                    "snap_km": threshold,
                    "sample": sample,
                    "statistical_target": "pooled_49_country_node_delta_distribution",
                    "weighting": label,
                    "country_count": 49,
                    "node_count": len(d),
                    "paired_population": w.sum(),
                    "p50_delta_h": p50,
                    "p90_delta_h": p90,
                    "tgr": p90 / p50 if p50 > 0 else np.nan,
                    "zero_denominator": not p50 > 0,
                }
            )
    pd.DataFrame(rows).to_csv(out / "health_pooled_node_tgr_49.csv", index=False)
    figure = pd.concat(fig, ignore_index=True)
    figure.to_csv(out / "figure4_facility_cluster_pw_delta_t_49.csv", index=False)
    old = pd.read_csv(
        cloud
        / "06_统计检验与结果数据/recalc_20261030_scope44/figure4_facility_cluster_pw_delta_t_44.csv"
    )
    keys = ["country", "snap_km", "sample", "facility_cluster_node"]
    check = old.merge(figure, on=keys, suffixes=("_old", "_new"), validate="one_to_one")
    require((len(check) == len(old)), ((len(check), len(old))))
    for col in [
        "paired_served_population",
        "pw_delta_t_h",
        "sum_population_times_delta_hours",
    ]:
        np.testing.assert_allclose(
            check[col + "_old"], check[col + "_new"], rtol=1e-8, atol=1e-7
        )
    variants = pd.read_csv(rowdir / "health_18variant_country_metrics_49.csv")
    summary = []
    ranks = []
    for keys, t in variants.groupby(
        ["facility_set", "threshold_km", "population_mapping"]
    ):
        v = t.tgr_delta_distribution_population_weighted
        ok = np.isfinite(v)
        w = t.included_population.to_numpy()
        coverage = t.one_hour_coverage_loss_percentage_points.to_numpy()
        valid = np.isfinite(coverage) & (w > 0)
        summary.append(
            dict(
                zip(["facility_set", "threshold_km", "population_mapping"], keys),
                country_count=len(t),
                defined_tgr_country_count=int(ok.sum()),
                country_equal_mean_tgr=v[ok].mean(),
                country_median_tgr=v[ok].median(),
                population_weighted_coverage_loss_percentage_points=(
                    np.average(coverage[valid], weights=w[valid])
                    if valid.any()
                    else np.nan
                ),
                undefined_country_names=";".join(sorted(t.loc[~ok, "country"])),
                scope="review_recalculation_49_20261030",
            )
        )
    pd.DataFrame(summary).to_csv(
        out / "health_18variant_descriptive_summary_49.csv", index=False
    )
    groups = list(
        variants.groupby(["facility_set", "threshold_km", "population_mapping"])
    )
    reference = next(
        t
        for k, t in groups
        if k[1] == 50
        and k[2] == "nearest_node"
        and "hospital_clinic_healthcentre" == k[0]
    ).set_index("country")
    for keys, t in groups:
        for metric in [
            "tgr_delta_distribution_population_weighted",
            "one_hour_coverage_loss_percentage_points",
        ]:
            a = reference[metric]
            b = t.set_index("country")[metric]
            matched = (
                pd.concat([a, b], axis=1, keys=["reference", "variant"])
                .replace([np.inf, -np.inf], np.nan)
                .dropna()
            )
            ranks.append(
                dict(
                    zip(["facility_set", "threshold_km", "population_mapping"], keys),
                    metric=metric,
                    n_common_defined_countries=len(matched),
                    spearman=(
                        matched.reference.corr(matched.variant, method="spearman")
                        if len(matched) > 1
                        else np.nan
                    ),
                    reference="hospital_clinic_healthcentre;50km;nearest_node legacy sensitivity geometry, separate from WGS84 primary routing",
                )
            )
    pd.DataFrame(ranks).to_csv(
        out / "health_variant_country_rank_correlations_49.csv", index=False
    )
    write(
        out / "local_pooled_and_figure4_manifest49.json",
        {
            "status": "PASS",
            "computed_at": now(),
            "country_count": 49,
            "input_archive_sha256": sha(archive),
            "local_source_sha256": sha(__file__),
            "figure4_44_country_replication": "PASS",
            "pooled_tgr": "Recomputed from all 49 node distributions, not an average of country or cohort TGRs",
            "outputs": {p.name: sha(p) for p in out.glob("*.csv")},
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--cloud", type=Path, required=True)
    a = p.parse_args()
    run(a.archive, a.cloud)
