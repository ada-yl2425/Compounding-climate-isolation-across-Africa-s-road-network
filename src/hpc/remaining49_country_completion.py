"""Finish inexpensive 49-country path, legacy-speed and denominator tables locally."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, io, tarfile
import numpy as np
import pandas as pd
from hpc.remaining49_pipeline import sha, write, now


def path_products(country, t, lookup):
    extras = []
    for r in t.itertuples(index=False):
        x = {"path_segment_count": len(r.baseline_path_road_ids)}
        for k in [
            "direct_delta_h",
            "net_delta_h",
            "rerouting_relief_pct_of_baseline",
            "path_length_weighted_speed_drop_fraction",
            "path_baseline_time_weighted_speed_drop_fraction",
            "path_arithmetic_mean_speed_drop_fraction",
            "uniform_length_weighted_speed_time_benchmark_fraction",
            "path_harmonic_speed_time_identity_fraction",
        ]:
            x[k] = np.nan
        if r.status == "connected":
            e = lookup.loc[list(r.baseline_path_road_ids)]
            require(
                (not e.synthetic.any()),
                ("Validation failed in remaining49_country_completion.py:14"),
            )
            np.testing.assert_allclose(
                [e.w0.sum(), e.w1.sum()],
                [r.t_baseline_h, r.t_fixed_extreme_h],
                rtol=1e-9,
                atol=1e-9,
            )
            s = 1 - e.w0 / e.w1
            sl = np.average(s, weights=e.length_km)
            harm = 1 - e.w0.sum() / e.w1.sum()
            x.update(
                direct_delta_h=r.t_fixed_extreme_h - r.t_baseline_h,
                net_delta_h=r.t_rerouted_extreme_h - r.t_baseline_h,
                rerouting_relief_pct_of_baseline=100
                * (r.t_fixed_extreme_h - r.t_rerouted_extreme_h)
                / r.t_baseline_h,
                path_length_weighted_speed_drop_fraction=sl,
                path_baseline_time_weighted_speed_drop_fraction=np.average(
                    s, weights=e.w0
                ),
                path_arithmetic_mean_speed_drop_fraction=s.mean(),
                uniform_length_weighted_speed_time_benchmark_fraction=(
                    sl / (1 - sl) if sl < 1 else np.nan
                ),
                path_harmonic_speed_time_identity_fraction=(
                    harm / (1 - harm) if harm < 1 else np.nan
                ),
            )
            np.testing.assert_allclose(
                x["path_harmonic_speed_time_identity_fraction"],
                r.direct_increase_pct / 100,
                rtol=1e-8,
                atol=1e-8,
            )
        extras.append(x)
    t = pd.concat(
        [
            t.drop(columns="baseline_path_road_ids").reset_index(drop=True),
            pd.DataFrame(extras),
        ],
        axis=1,
    )
    t.insert(0, "country", country)
    t["scope"] = "review_recalculation_49_20261030"
    usable = t.loc[t.status == "connected"]
    summaries = []
    for mode in ["equal", "population_product"]:
        weight = (
            np.ones(len(usable)) if mode == "equal" else usable.od_weight.to_numpy()
        )
        r = {
            "country": country,
            "weighting": mode,
            "n_all_OD_pairs": len(t),
            "n_connected": len(usable),
            "n_same_snapped_node": int((t.status == "same_snapped_node").sum()),
            "n_unreachable": int((t.status == "unreachable").sum()),
            "scope": "review_recalculation_49_20261030",
            "aggregation_order": "weighted mean of per-OD quantities on identical connected OD sample; ratio-of-means and mean-of-ratios named separately",
        }
        if len(usable) and weight.sum() > 0:
            for k in [
                "t_baseline_h",
                "t_fixed_extreme_h",
                "t_rerouted_extreme_h",
                "direct_delta_h",
                "net_delta_h",
                "direct_increase_pct",
                "net_increase_pct",
                "rerouting_relief_h",
                "rerouting_relief_pct_of_baseline",
                "path_length_weighted_speed_drop_fraction",
                "path_baseline_time_weighted_speed_drop_fraction",
                "uniform_length_weighted_speed_time_benchmark_fraction",
            ]:
                r["mean_" + k] = np.average(usable[k], weights=weight)
            s = 100 * r["mean_path_length_weighted_speed_drop_fraction"]
            r["net_time_AR_vs_same_path_length_weighted_speed"] = (
                r["mean_net_increase_pct"] / s if s > 0 else np.nan
            )
            r["fixed_time_AR_vs_same_path_length_weighted_speed"] = (
                r["mean_direct_increase_pct"] / s if s > 0 else np.nan
            )
            e0 = np.average(1 / usable.t_baseline_h, weights=weight)
            e1 = np.average(1 / usable.t_rerouted_extreme_h, weights=weight)
            r.update(
                OD_efficiency_normal_per_h=e0,
                OD_efficiency_extreme_per_h=e1,
                OD_efficiency_loss_pct=100 * (1 - e1 / e0),
                OD_efficiency_AR_vs_same_path_speed=(
                    100 * (1 - e1 / e0) / s if s > 0 else np.nan
                ),
            )
        r["causal_interpretation"] = (
            "path cost and rerouting decomposition only; not identified extra causal topology amplification"
        )
        summaries.append(r)
    return t, pd.DataFrame(summaries)


def run(cloud):
    base = cloud / "06_统计检验与结果数据"
    old = base / "recalc_20261030_scope44"
    country = base / "recalc_20261030_scope49_country_rows"
    out = base / "recalc_20261030_scope49_complete"
    require_path(out).mkdir(exist_ok=True)
    archive = (
        cloud
        / "02_derived_checkpoints/reviewer_recalculation/20261030_five_repaired/archives/analysis5.tar.gz"
    )
    pairs = []
    summaries = []
    roads = {}
    with tarfile.open(archive, "r|gz") as tar:
        for m in tar:
            if not m.isfile() or "/layer=country/" not in m.name:
                continue
            c = next(
                x.split("=", 1)[1]
                for x in Path(m.name).parts
                if x.startswith("country=")
            )
            if m.name.endswith("/physical_roads.parquet"):
                roads[c] = pd.read_parquet(
                    io.BytesIO(tar.extractfile(m).read())
                ).set_index("road_id")
            elif m.name.endswith("/route_decomposition.parquet"):
                p, s = path_products(
                    c,
                    pd.read_parquet(io.BytesIO(tar.extractfile(m).read())),
                    roads.pop(c),
                )
                pairs.append(p)
                summaries.append(s)
    require(
        (len(pairs) == 5), ("Validation failed in remaining49_country_completion.py:44")
    )
    for name, tables in [
        ("country_OD_path_exposure_details", pairs),
        ("country_matched_path_amplification", summaries),
    ]:
        a = pd.read_csv(old / (name + "_44.csv"))
        merged = pd.concat([a, *tables], ignore_index=True)
        require(
            (merged.country.nunique() == 49),
            ("Validation failed in remaining49_country_completion.py:46"),
        )
        merged["source_cohort"] = np.where(
            merged.country.isin(
                ["Congo", "Gambia", "IvoryCoast", "Swaziland", "Tanzania"]
            ),
            "repaired_5",
            "44",
        )
        merged.to_csv(out / (name + "_49.csv"), index=False)
    archive = (
        cloud
        / "02_derived_checkpoints/road_speed/terrain_speed_five_repaired_20261030/archives/speed5.tar.gz"
    )
    with tarfile.open(archive, "r|gz") as tar:
        for m in tar:
            if (
                not m.isfile()
                or not m.name.startswith("audits/legacy_speed_comparison/")
                or not m.name.endswith(".csv")
            ):
                continue
            name = Path(m.name).name
            new = pd.read_csv(io.BytesIO(tar.extractfile(m).read()))
            a = pd.read_csv(old / name.replace("_5.csv", "_44.csv"))
            t = pd.concat([a, new], ignore_index=True)
            require(
                (t.country.nunique() == 49),
                ("Validation failed in remaining49_country_completion.py:51"),
            )
            t.to_csv(out / name.replace("_5.csv", "_49.csv"), index=False)
    health = pd.read_csv(country / "health_country_summary_49.csv")
    exclusion = health[
        [
            "country",
            "snap_km",
            "sample",
            "total_country_population",
            "included_population",
        ]
    ].copy()
    exclusion["excluded_population"] = (
        exclusion.total_country_population - exclusion.included_population
    )
    exclusion["excluded_fraction"] = (
        exclusion.excluded_population / exclusion.total_country_population
    )
    exclusion.to_csv(out / "population_exclusion_audit_49.csv", index=False)
    speed = pd.read_csv(country / "speed_independent_checks_49.csv")
    require(
        (speed.country.nunique() == 49 and len(speed) == 784),
        ("Validation failed in remaining49_country_completion.py:53"),
    )
    write(
        out / "country_completion_manifest49.json",
        {
            "status": "PASS",
            "computed_at": now(),
            "country_count": 49,
            "speed_phase_checks": len(speed),
            "new_five_national_paths_independently_reproduced": True,
            "cohort_sources": "44 frozen country rows plus repaired five; no global metric inferred by concatenation",
            "source_sha256": sha(__file__),
            "outputs": {p.name: sha(p) for p in out.glob("*.csv")},
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cloud", type=Path, required=True)
    a = p.parse_args()
    run(a.cloud)
