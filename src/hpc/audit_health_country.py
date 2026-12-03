"""Reproduce national healthcare routing, allocation and 18 variants by country.

Uses the same definitions as the completed 44-country audit. No global ranking.
"""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, hashlib, json
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from sensitivity.health_variant_grid_sensitivity import cached_midpoint_segment_points
from sensitivity.health_access_sensitivity import filter_facilities, FACILITY_SETS
from hpc.run_health_metrics_partition import summary


def avg(v, w):
    return float(np.average(v, weights=w)) if len(w) and w.sum() > 0 else np.nan


def wq(x, w, q):
    ok = np.isfinite(x) & np.isfinite(w) & (w > 0)
    x, w = x[ok], w[ok]
    if not len(x):
        return np.nan
    k = np.argsort(x, kind="stable")
    return float(x[k[min(np.searchsorted(np.cumsum(w[k]), q * w.sum()), len(k) - 1)]])


def mean(x, w):
    ok = np.isfinite(x) & (w > 0)
    return float(np.average(x[ok], weights=w[ok])) if ok.any() else np.nan


def details(c, d, network, scope, country_summary):
    spatial = []
    groups = []
    clusters = []
    flows = []
    products = []
    ledger = []
    node, fac, pop = (
        d["node_accessibility.parquet"],
        d["facility_assignment.parquet"],
        d["population_assignment.parquet"],
    )
    # Reuse saved geodesic distances, not an invented off-network travel time.
    for threshold in [25, 50, 100]:
        for label, mask in [
            ("included", pop.inside_country & pop[f"included_{threshold}km"]),
            ("excluded", pop.inside_country & ~pop[f"included_{threshold}km"]),
        ]:
            a = pop.loc[mask]
            w = a.population.to_numpy()
            row = {
                "country": c,
                "snap_km": threshold,
                "population_group": label,
                "population": float(w.sum()),
                "pixel_count": len(a),
                "network_time_for_excluded": "not_estimable",
                "distance_source": "saved C05 nearest_facility_km_pilot and healthcare WGS84 LCC snap distances",
                "scope": scope["scope_id"],
            }
            for metric in ["lcc_snap_km", "nearest_facility_km_pilot"]:
                x = a[metric].to_numpy(float)
                row[metric + "_population_weighted_mean"] = mean(x, w)
                for q in [0.1, 0.5, 0.9]:
                    row[metric + f"_population_weighted_q{int(q*100)}"] = wq(x, w, q)
            for metric in ["lon", "lat"]:
                row["population_weighted_" + metric] = mean(
                    a[metric].to_numpy(float), w
                )
            spatial.append(row)
        a = spatial[-2]["population"]
        b = spatial[-1]["population"]
        expected = country_summary.loc[
            (country_summary.snap_km == threshold)
            & (country_summary["sample"] == "own")
        ].iloc[0]
        np.testing.assert_allclose(a, expected.included_population, rtol=1e-9, atol=0.1)
        np.testing.assert_allclose(
            a + b, expected.total_country_population, rtol=1e-9, atol=0.1
        )
    # Independently reproduce pressure routing destinations on each national graph only.
    roads = pd.read_parquet(
        network / ("country=" + c) / "layer=country/physical_roads.parquet"
    )
    ids = {v: i for i, v in enumerate(node.node)}
    e = roads.loc[roads.u.isin(ids) & roads.v.isin(ids)]
    edges = pd.DataFrame({"u": e.u.map(ids), "v": e.v.map(ids), "w": e.w1})
    edges = (
        pd.concat([edges, edges.rename(columns={"u": "v", "v": "u"})])
        .groupby(["u", "v"], as_index=False)
        .w.min()
    )
    graph = coo_matrix(
        (edges.w, (edges.u, edges.v)), shape=(len(node), len(node))
    ).tocsr()
    for threshold in [25, 50, 100]:
        retained = fac.loc[fac.snap_km <= threshold].copy()
        source_nodes = np.unique(retained.lcc_node)
        sources = np.array([ids[int(x)] for x in source_nodes], dtype=int)
        if len(sources):
            t1, _, destination = dijkstra(
                graph,
                directed=False,
                indices=sources,
                min_only=True,
                return_predecessors=True,
            )
            dest = np.full(len(node), -1, dtype=np.int64)
            ok = destination >= 0
            dest[ok] = node.node.to_numpy()[destination[ok]]
        else:
            t1 = np.full(len(node), np.inf)
            dest = np.full(len(node), -1, dtype=np.int64)
        archived = node[f"t_extreme_{threshold}km_h"].to_numpy()
        np.testing.assert_allclose(t1, archived, rtol=1e-9, atol=1e-9)
        t0 = node[f"t_normal_{threshold}km_h"].to_numpy()
        baseline = node[f"baseline_facility_node_{threshold}km"].to_numpy()
        facility_clusters = retained.groupby("lcc_node").agg(
            facilities_at_same_snapped_node=("fid", "size"),
            representative_fid=("fid", "min"),
        )
        for sample in ["own", "common_25km"]:
            weights = node[
                f'population_{threshold if sample=="own" else 25}km'
            ].to_numpy()
            keep = (weights > 0) & np.isfinite(t0) & np.isfinite(t1)
            delta = t1[keep] - t0[keep]
            w = weights[keep]
            a = t0[keep]
            b = t1[keep]
            order = np.argsort(a, kind="stable")
            cdf = np.cumsum(w[order]) / w.sum() if w.sum() else np.array([])
            defs = {
                "legacy_baseline_P40_to_P60": (cdf >= 0.4) & (cdf <= 0.6),
                "legacy_baseline_above_P80": cdf > 0.8,
            }
            vals = {}
            for label, mask in defs.items():
                ind = order[mask]
                ww = w[ind]
                value = mean(delta[ind], ww)
                vals[label] = value
                groups.append(
                    {
                        "country": c,
                        "snap_km": threshold,
                        "sample": sample,
                        "group_definition": label,
                        "n_nodes": len(ind),
                        "population": float(ww.sum()),
                        "mean_baseline_h": mean(a[ind], ww),
                        "mean_extreme_h": mean(b[ind], ww),
                        "mean_delta_h": value,
                        "mean_relative_delta": mean(
                            np.divide(
                                delta[ind],
                                a[ind],
                                out=np.full(len(ind), np.nan),
                                where=a[ind] > 0,
                            ),
                            ww,
                        ),
                        "scope": scope["scope_id"],
                        "interpretation": "legacy baseline-time CDF groups; separate from delta distribution Q90/Q50 TGR",
                    }
                )
            mid, upper = (
                vals["legacy_baseline_P40_to_P60"],
                vals["legacy_baseline_above_P80"],
            )
            ledger.append(
                {
                    "country": c,
                    "snap_km": threshold,
                    "sample": sample,
                    "n_all_nodes": len(node),
                    "n_positive_population_nodes": int((weights > 0).sum()),
                    "n_paired_reachable_nodes": int(keep.sum()),
                    "included_population": float(weights.sum()),
                    "paired_population": float(w.sum()),
                    "delta_Q50_h": wq(delta, w, 0.5),
                    "delta_Q90_h": wq(delta, w, 0.9),
                    "legacy_group_mid_mean_delta_h": mid,
                    "legacy_group_upper_mean_delta_h": upper,
                    "legacy_group_upper_over_mid_delta": (
                        upper / mid if mid > 0 else np.nan
                    ),
                    "group_ratio_undefined_reason": (
                        "" if mid > 0 else "mid_group_delta_nonpositive_or_missing"
                    ),
                    "time_unit": "hours",
                    "scope": scope["scope_id"],
                }
            )
            for h in [0.5, 1.0, 2.0, 4.0]:
                normal = float(weights[(weights > 0) & (t0 <= h)].sum())
                extreme = float(weights[(weights > 0) & (t1 <= h)].sum())
                net = normal - extreme
                products.append(
                    {
                        "country": c,
                        "snap_km": threshold,
                        "sample": sample,
                        "coverage_threshold_h": h,
                        "included_population": float(weights.sum()),
                        "normal_covered_population": normal,
                        "extreme_covered_population": extreme,
                        "net_coverage_loss_population": net,
                        "coverage_loss_fraction": (
                            net / weights.sum() if weights.sum() else np.nan
                        ),
                        "coverage_loss_percentage_points": (
                            100 * net / weights.sum() if weights.sum() else np.nan
                        ),
                        "population_times_loss_fraction_people": net,
                        "population_times_loss_percentage_points_people_pp": 100 * net,
                        "factor_between_products": 100,
                        "scope": scope["scope_id"],
                    }
                )
            # One population allocation per snapped facility cluster, with true normal/extreme source nodes.
            allocation = pd.DataFrame(
                {
                    "baseline_cluster": baseline,
                    "extreme_cluster": dest,
                    "population": weights,
                    "normal_h": t0,
                    "extreme_h": t1,
                }
            )
            allocation = allocation.loc[allocation.population > 0]
            flow = allocation.groupby(
                ["baseline_cluster", "extreme_cluster"], as_index=False
            ).population.sum()
            for row in flow.to_dict("records"):
                flows.append(
                    {
                        "country": c,
                        "snap_km": threshold,
                        "sample": sample,
                        **row,
                        "scope": scope["scope_id"],
                    }
                )
            totals = {}
            for phase, key in [
                ("normal", "baseline_cluster"),
                ("extreme", "extreme_cluster"),
            ]:
                alloc = allocation.loc[allocation[key] >= 0]
                totals[phase] = float(alloc.population.sum())
                sums = alloc.groupby(key).population.sum()
                for destination_node, info in facility_clusters.iterrows():
                    clusters.append(
                        {
                            "country": c,
                            "snap_km": threshold,
                            "sample": sample,
                            "phase": phase,
                            "facility_cluster_node": int(destination_node),
                            "representative_fid": info.representative_fid,
                            "facilities_at_same_snapped_node": int(
                                info.facilities_at_same_snapped_node
                            ),
                            "assigned_population": float(
                                sums.get(destination_node, 0.0)
                            ),
                            "all_source_facilities": len(fac),
                            "retained_facilities": len(retained),
                            "excluded_facilities": len(fac) - len(retained),
                            "facility_identity_interpretation": "facilities with identical snapped node form one indistinguishable routing cluster; population counted once, not duplicated per fid",
                            "scope": scope["scope_id"],
                        }
                    )
                np.testing.assert_allclose(
                    totals[phase],
                    float(weights[np.isfinite(t0 if phase == "normal" else t1)].sum()),
                    rtol=1e-9,
                    atol=0.1,
                )
        print("HEALTH_DETAIL_PASS", c, "snap", threshold, flush=True)
    return {
        "health_population_spatial_comparison": spatial,
        "health_quantile_and_group_denominator_ledger": ledger,
        "facility_cluster_service_population": clusters,
        "facility_cluster_population_flows": flows,
        "coverage_population_unit_audit": products,
    }


def variants(c, d, network, scope):
    rows = []
    ledgers = []
    plot = []
    variant_rows = []
    n, fac, pop = (
        d["node_accessibility.parquet"],
        d["facility_assignment.parquet"],
        d["population_assignment.parquet"],
    )
    # Preserve the original P40--P60 / >P80 group definition AND buffering eligibility.
    for threshold in [25, 50, 100]:
        t0 = n[f"t_normal_{threshold}km_h"].to_numpy()
        t1 = n[f"t_extreme_{threshold}km_h"].to_numpy()
        fix = n[f"t_fixed_baseline_route_{threshold}km_h"].to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            dd = fix - t0
            raw = t1 - t0
            legacy_delta = np.maximum(raw, 0.0)
            buf = np.where(
                (dd > 0) & np.isfinite(legacy_delta),
                np.clip(1 - legacy_delta / dd, 0, 1),
                np.where(dd == 0, np.where(legacy_delta == 0, 1.0, 0.0), np.nan),
            )
        for sample in ["own", "common_25km"]:
            w = n[f'population_{threshold if sample=="own" else 25}km'].to_numpy()
            valid = np.isfinite(t0) & (t0 < 1e6) & (w > 0) & np.isfinite(buf)
            idx = np.flatnonzero(valid)
            # pandas default sort preserves the archived script's original tie handling.
            ordered = (
                pd.DataFrame({"t_normal": t0[idx]}, index=idx)
                .sort_values("t_normal")
                .index.to_numpy()
            )
            cdf = (
                np.cumsum(w[ordered]) / w[ordered].sum()
                if len(ordered)
                else np.array([])
            )
            groups = {
                "p50_baseline_P40_to_P60": (
                    ordered[(cdf >= 0.4) & (cdf <= 0.6)]
                    if len(ordered) >= 20
                    else np.array([], dtype=int)
                ),
                "p90_baseline_above_P80": (
                    ordered[cdf > 0.8]
                    if len(ordered) >= 20
                    else np.array([], dtype=int)
                ),
            }
            rec = {
                "country": c,
                "snap_km": threshold,
                "sample": sample,
                "group_eligible_nodes": len(idx),
                "group_eligible_population": float(w[idx].sum()),
                "buffering_invalid_excluded_nodes": int(
                    ((w > 0) & ~np.isfinite(buf)).sum()
                ),
                "scope": scope["scope_id"],
                "group_tie_policy": "original pandas sort_values default; CDF position, no fractional splitting of tied node weights",
                "group_minimum_eligible_nodes": 20,
            }
            for label, ind in groups.items():
                v = {
                    "country": c,
                    "snap_km": threshold,
                    "sample": sample,
                    "group_definition": label,
                    "n_nodes": len(ind),
                    "population": float(w[ind].sum()),
                    "mean_baseline_h": avg(t0[ind], w[ind]),
                    "mean_extreme_h": avg(t1[ind], w[ind]),
                    "mean_delta_h": avg(raw[ind], w[ind]),
                    "mean_legacy_nonnegative_delta_h": avg(legacy_delta[ind], w[ind]),
                    "mean_direct_degradation_h": avg(dd[ind], w[ind]),
                    "population_weighted_buffering": avg(buf[ind], w[ind]),
                    "scope": scope["scope_id"],
                    "eligibility": "original finite buffering, finite baseline<1e6h, positive population; >=20 eligible nodes required",
                    "negative_delta_policy": "raw delta retained; original nonnegative delta shown separately only to reproduce legacy buffering definition",
                }
                rows.append(v)
                for k in [
                    "n_nodes",
                    "population",
                    "mean_delta_h",
                    "mean_legacy_nonnegative_delta_h",
                    "population_weighted_buffering",
                ]:
                    rec[label + "_" + k] = v[k]
            mid = rec["p50_baseline_P40_to_P60_mean_delta_h"]
            high = rec["p90_baseline_above_P80_mean_delta_h"]
            rec["legacy_group_upper_over_mid_raw_delta"] = (
                high / mid if mid > 0 else np.nan
            )
            rec["group_ratio_undefined_reason"] = (
                "" if mid > 0 else "middle-group raw delta nonpositive or group missing"
            )
            ledgers.append(rec)
            a = summary(
                t0, t1, w, float(pop.loc[pop.inside_country, "population"].sum())
            )
            plot.append({**rec, **a})
    # Full rerouting for the 3 x 3 x 2 sensitivity grid, using original cached-midpoint geometry choice.
    # Unlike the old proxy, do not infer new facility-set times by adding distance/40 or distance/30.
    roads = pd.read_parquet(
        network / ("country=" + c) / "layer=country/physical_roads.parquet"
    )
    ids = {v: i for i, v in enumerate(n.node)}
    e = roads.loc[roads.u.isin(ids) & roads.v.isin(ids)]
    graphs = []
    for col in ["w0", "w1"]:
        p = pd.DataFrame({"u": e.u.map(ids), "v": e.v.map(ids), "w": e[col]})
        p = (
            pd.concat([p, p.rename(columns={"u": "v", "v": "u"})])
            .groupby(["u", "v"], as_index=False)
            .w.min()
        )
        graphs.append(coo_matrix((p.w, (p.u, p.v)), shape=(len(n), len(n))).tocsr())
    xy = n[["lon", "lat"]].to_numpy()
    node_tree = cKDTree(xy)
    seg, segsource = cached_midpoint_segment_points(xy, 120000)
    seg_tree = cKDTree(seg)
    seg_to_node = node_tree.query(seg)[1]
    pixels = pop.loc[pop.inside_country & (pop.population > 0)]
    pxy = pixels[["lon", "lat"]].to_numpy()
    pw = pixels.population.to_numpy()
    total = float(pw.sum())
    fac = fac.copy()
    fac["_text"] = (
        fac.amenity.fillna("").astype(str).str.lower()
        + " "
        + fac["name"].fillna("").astype(str).str.lower()
    )
    for mapping, tree, to_node in [
        ("nearest_node", node_tree, np.arange(len(n))),
        ("nearest_segment_proxy", seg_tree, seg_to_node),
    ]:
        pdist, pindex = tree.query(pxy)
        pdist *= 111.0
        mapped = to_node[pindex]
        for facility_set in FACILITY_SETS:
            selected = filter_facilities(fac, facility_set)
            fxy = selected[["lon", "lat"]].to_numpy()
            fd, fi = (
                tree.query(fxy)
                if len(selected)
                else (np.array([]), np.array([], dtype=int))
            )
            fd *= 111.0
            for threshold in [25, 50, 100]:
                included = pdist <= threshold
                weights = np.bincount(
                    mapped[included], weights=pw[included], minlength=len(n)
                )
                sources = np.unique(to_node[fi[fd <= threshold]])
                if len(sources):
                    t0 = dijkstra(
                        graphs[0], directed=False, indices=sources, min_only=True
                    )
                    t1 = dijkstra(
                        graphs[1], directed=False, indices=sources, min_only=True
                    )
                else:
                    t0 = t1 = np.full(len(n), np.inf)
                metrics = summary(t0, t1, weights, total)
                normal = metrics["covered_population_normal_1h"]
                extreme = metrics["covered_population_extreme_1h"]
                variant_rows.append(
                    {
                        "country": c,
                        "facility_set": facility_set,
                        "threshold_km": threshold,
                        "population_mapping": mapping,
                        "facilities_total": len(selected),
                        "facilities_retained": int((fd <= threshold).sum()),
                        "n_facility_source_nodes": len(sources),
                        "population_pixels": len(pixels),
                        "excluded_population": total - float(weights.sum()),
                        **metrics,
                        "one_hour_coverage_loss_relative_to_normal": (
                            (normal - extreme) / normal if normal > 0 else np.nan
                        ),
                        "one_hour_coverage_loss_percentage_points": (
                            100 * (normal - extreme) / weights.sum()
                            if weights.sum() > 0
                            else np.nan
                        ),
                        "status": (
                            "ok"
                            if len(sources) and weights.sum() > 0
                            else "no_facilities_or_included_population"
                        ),
                        "routing": "independent multi-source Dijkstra each scenario on corrected national physical graph; no additive access-distance proxy",
                        "population_sampling": "all positive inside-country pixels; no population-weighted subsampling",
                        "snap_distance_convention": "legacy sensitivity Euclidean lon/lat degrees times111; primary main analysis remains WGS84 16-neighbor refinement",
                        "segment_source": (
                            segsource
                            if mapping == "nearest_segment_proxy"
                            else "national_LCC_nodes"
                        ),
                        "scope": scope["scope_id"],
                    }
                )
    print("FIGURE_GROUPS_AND_18_ROUTED_VARIANTS_PASS", c, flush=True)
    return {
        "health_legacy_baseline_groups": rows,
        "health_baseline_group_eligibility": ledgers,
        "figure3_unranked_data": plot,
        "health_18variant_country_metrics": variant_rows,
    }


def run(args):
    c = args.country
    scope = json.loads(args.scope.read_text())
    require(
        (c in scope["included_countries"]),
        ("Validation failed in audit_health_country.py:121"),
    )
    source = args.health_root / ("country=" + c)
    meta = json.loads((source / "health_metadata.json").read_text())

    def sha(p):
        h = hashlib.sha256()
        with Path(p).open("rb") as f:
            for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()

    for name, expected in meta["output_sha256"].items():
        require((sha(source / name) == expected), (name))
    data = {
        name: pd.read_parquet(source / name)
        for name in [
            "node_accessibility.parquet",
            "facility_assignment.parquet",
            "population_assignment.parquet",
        ]
    }
    tables = details(
        c, data, args.network_root, scope, pd.read_csv(source / "health_summary.csv")
    )
    tables.update(variants(c, data, args.network_root, scope))
    require(
        (len(tables["health_18variant_country_metrics"]) == 18),
        ("Validation failed in audit_health_country.py:133"),
    )
    tables["health_country_summary"] = (
        pd.read_csv(source / "health_summary.csv")
        .assign(scope=scope["scope_id"])
        .to_dict("records")
    )
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        pd.DataFrame(rows).to_csv(args.output / (name + ".csv"), index=False)
    report = {
        "status": "PASS",
        "country": c,
        "scope_id": scope["scope_id"],
        "national_pressure_routing_reproduction": "PASS at 25/50/100km",
        "facility_population_conservation": "PASS; identical snapped facilities clustered",
        "variants": 18,
        "global_rankings": "DEFERRED",
        "source_sha256": sha(__file__),
        "health_metadata_sha256": sha(source / "health_metadata.json"),
        "outputs": {p.name: sha(p) for p in args.output.glob("*.csv")},
    }
    (args.output / "audit_manifest.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ["scope", "health-root", "network-root", "output"]:
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--country", required=True)
    run(p.parse_args())
