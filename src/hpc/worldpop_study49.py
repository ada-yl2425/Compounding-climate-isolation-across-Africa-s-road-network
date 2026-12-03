"""Original WorldPop demand layer on the corrected continental LCC.

Regional capital/megacity OD and stratified population-demand intervention layers
are distinct. NI uses source blocks and exact predecessor-tree dependency sums.
"""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, ast, ctypes, hashlib, json, math, os, subprocess, traceback
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix, save_npz, load_npz
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from hpc.remaining49_pipeline import SHARED, registry, write, sha, now


def contract(root):
    return json.loads((root / "config/study_contract.json").read_text())


def make_csr(pairs, n, field):
    a = pairs.u.to_numpy(dtype=np.int32)
    b = pairs.v.to_numpy(dtype=np.int32)
    rows = np.r_[a, b]
    cols = np.r_[b, a]
    values = np.r_[pairs[field].to_numpy(float), pairs[field].to_numpy(float)]
    graph = coo_matrix((values, (rows, cols)), shape=(n, n)).tocsr()
    graph.sort_indices()
    return graph


def graph_inputs(root):
    from hpc.physical_interventions import projection

    source = Path(contract(root)["regional_source_root"]) / "results/africa"
    manifest = json.loads((source / "manifest.json").read_text())
    require(
        (manifest["status"] == "PASS" and manifest["country_count"] == 49),
        ("Validation failed in worldpop_study49.py:26"),
    )
    regional = root / "results/africa"
    require_path(regional).mkdir(parents=True, exist_ok=True)
    for p in source.iterdir():
        if p.is_file():
            if p.name in manifest["outputs"]:
                require(
                    (sha(p) == manifest["outputs"][p.name]),
                    ("Validation failed in worldpop_study49.py:30"),
                )
            if not (regional / p.name).exists():
                os.link(p, regional / p.name)
    roads = pd.read_parquet(source / "physical_roads.parquet")
    nodes = pd.read_parquet(source / "nodes.parquet").set_index("node")
    p0 = projection(roads, "w0").sort_values(["a", "b"], kind="stable")
    g = make_csr(p0, int(nodes.index.max()) + 1, "w0")
    _, labels = connected_components(g, directed=False)
    sizes = np.bincount(labels)
    lcc = int(sizes.argmax())
    keep = np.flatnonzero(labels == lcc)
    mapping = np.full(len(labels), -1, dtype=np.int32)
    mapping[keep] = np.arange(len(keep), dtype=np.int32)
    all_counts = roads.loc[~roads.synthetic].groupby("country").size()
    roads = (
        roads.loc[
            (labels[roads.u.to_numpy()] == lcc) & (labels[roads.v.to_numpy()] == lcc)
        ]
        .copy()
        .reset_index(drop=True)
    )
    roads["u"] = mapping[roads.u.to_numpy()]
    roads["v"] = mapping[roads.v.to_numpy()]
    n = nodes.loc[keep].reset_index().rename(columns={"node": "regional_node"})
    n["node"] = np.arange(len(n), dtype=np.int32)
    out = root / "results/worldpop_graph"
    require_path(out).mkdir(parents=True, exist_ok=True)
    roads.to_parquet(out / "physical_roads.parquet", index=False, compression="zstd")
    n.to_parquet(out / "nodes.parquet", index=False, compression="zstd")
    p0 = projection(roads, "w0").sort_values(["a", "b"], kind="stable")
    p1 = projection(roads, "w1").sort_values(["a", "b"], kind="stable")
    require(
        (np.array_equal(p0[["a", "b"]], p1[["a", "b"]])),
        ("Validation failed in worldpop_study49.py:43"),
    )
    normal = make_csr(p0, len(n), "w0")
    stress = make_csr(p1, len(n), "w1")
    require(
        (
            np.array_equal(normal.indptr, stress.indptr)
            and np.array_equal(normal.indices, stress.indices)
        ),
        ("Validation failed in worldpop_study49.py:45"),
    )
    require(
        (normal.indices.dtype == np.int32 and normal.indptr.dtype == np.int32),
        ("Validation failed in worldpop_study49.py:46"),
    )
    save_npz(out / "normal_csr.npz", normal)
    save_npz(out / "stress_csr.npz", stress)
    a = p0.u.to_numpy(dtype=np.int32)
    b = p0.v.to_numpy(dtype=np.int32)
    ids = np.arange(len(p0), dtype=np.int32)
    idgraph = coo_matrix(
        (np.r_[ids, ids], (np.r_[a, b], np.r_[b, a])), shape=normal.shape
    ).tocsr()
    require(
        (np.array_equal(idgraph.indices, normal.indices)),
        ("Validation failed in worldpop_study49.py:49"),
    )
    np.save(out / "normal_csr_edge_id.npy", idgraph.data.astype(np.int32))
    np.save(out / "normal_projection_road_index.npy", p0.index.to_numpy(dtype=np.int64))
    # Both projections share endpoint-pair order; every original physical road is retained.
    dtype = np.dtype([("a", np.int32), ("b", np.int32)])
    keys = np.empty(len(p0), dtype=dtype)
    keys["a"] = p0.a
    keys["b"] = p0.b
    query = np.empty(len(roads), dtype=dtype)
    query["a"] = np.minimum(roads.u, roads.v)
    query["b"] = np.maximum(roads.u, roads.v)
    pair_index = np.searchsorted(keys, query)
    require(
        (np.array_equal(keys[pair_index], query)),
        ("Validation failed in worldpop_study49.py:55"),
    )
    np.save(out / "road_pair_index.npy", pair_index.astype(np.int32))
    row = np.repeat(np.arange(len(n), dtype=np.int32), np.diff(normal.indptr))
    forward = row < normal.indices
    positions = np.empty((len(p0), 2), dtype=np.int32)
    positions[idgraph.data[forward], 0] = np.flatnonzero(forward)
    positions[idgraph.data[~forward], 1] = np.flatnonzero(~forward)
    np.save(out / "pair_csr_positions.npy", positions)
    counts = roads.loc[~roads.synthetic].groupby("country").size()
    pd.DataFrame(
        [
            {
                "country": r["speed_country"],
                "regional_physical_roads": int(all_counts.get(r["speed_country"], 0)),
                "continental_lcc_physical_roads": int(
                    counts.get(r["speed_country"], 0)
                ),
                "included_in_intervention_lcc": r["speed_country"] in counts,
            }
            for r in registry(root)
        ]
    ).to_csv(out / "country_lcc_scope.csv", index=False)
    lib = root / "code/build/libweighted_tree_ni.so"
    require_path(lib.parent).mkdir(exist_ok=True)
    source_cpp = root / "code/src/hpc/weighted_tree_ni.cpp"
    subprocess.run(
        [
            "g++",
            "-O3",
            "-std=c++11",
            "-shared",
            "-fPIC",
            str(source_cpp),
            "-o",
            str(lib),
        ],
        check=True,
    )
    write(
        out / "graph_manifest.json",
        {
            "status": "PASS",
            "source_regional_manifest_sha256": sha(source / "manifest.json"),
            "source_country_count": 49,
            "intervention_countries": sorted(counts.index),
            "n_lcc_nodes": len(n),
            "n_physical_roads": int((~roads.synthetic).sum()),
            "n_synthetic": int(roads.synthetic.sum()),
            "n_projected_pairs": len(p0),
            "lcc_component_original_label": lcc,
            "NI_ties": "Independent min normal/pressure projection, road_id ascending for parallel ties; one deterministic predecessor tree from SciPy Dijkstra on sorted CSR",
            "cpp_source_sha256": sha(source_cpp),
            "compiled_library_sha256": sha(lib),
            "compiler": subprocess.check_output(
                ["g++", "--version"], text=True
            ).splitlines()[0],
        },
    )
    print("WORLDPOP_LCC_GRAPH", len(n), len(roads), len(p0), flush=True)


def aggregate_legacy_grid(src):
    """Same float32 coarse-block fallback as the original, bounded by one coarse row."""
    import rasterio
    from rasterio.windows import Window

    scale = max(1, round(0.5 / src.res[0]))
    nh = max(1, src.height // scale)
    nw = max(1, src.width // scale)
    try:
        agg = src.read(1, out_shape=(nh, nw), resampling=rasterio.enums.Resampling.sum)
        method = "original Resampling.sum read"
    except Exception:
        agg = np.empty((nh, nw), dtype=np.float32)
        for row in range(nh):
            raw = src.read(1, window=Window(0, row * scale, nw * scale, scale)).astype(
                np.float32
            )
            raw = np.where((raw == src.nodata) | ~np.isfinite(raw), 0.0, raw)
            require(
                (raw.shape == (scale, nw * scale)),
                ("Validation failed in worldpop_study49.py:80"),
            )
            agg[row] = raw.reshape(1, scale, nw, scale).sum(axis=(1, 3))[0]
        method = "original float32 block sum, streamed one coarse row at a time"
    if src.nodata is not None:
        agg = np.where(agg == src.nodata * scale**2, 0.0, agg)
    agg = np.where(np.isfinite(agg), agg, 0.0)
    return agg, scale, method


def demand(root):
    import rasterio

    node = pd.read_parquet(root / "results/worldpop_graph/nodes.parquet")
    tree = cKDTree(node[["lon", "lat"]].to_numpy())
    rows = pd.read_csv(SHARED / "c05-input49-20261028/inputs/c05_input_registry.csv")
    require((len(rows) == 49), ("Validation failed in worldpop_study49.py:90"))
    bycountry = rows.set_index("country_folder")
    names = set(bycountry.index)
    original = root / "code/src/preprocessing/bottleneck_network.py"
    mapping = next(
        ast.literal_eval(x.value)
        for x in ast.parse(original.read_text()).body
        if isinstance(x, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "FOLDER_TO_ISO" for t in x.targets)
    )
    rural = []
    points = []
    sources = []
    for c, iso in sorted(mapping.items()):
        if c not in names:
            continue
        r = bycountry.loc[c]
        require((r.iso3 == iso), ("Validation failed in worldpop_study49.py:96"))
        path = (
            SHARED
            / "c05-input49-20261028/inputs/population"
            / (iso.lower() + "_ppp_2020_UNadj_constrained.tif")
        )
        require(
            (
                path.stat().st_size == r.worldpop_bytes
                and sha(path) == r.worldpop_sha256
            ),
            ("Validation failed in worldpop_study49.py:97"),
        )
        with rasterio.open(path) as src:
            agg, scale, method = aggregate_legacy_grid(src)
            nh, nw = agg.shape
            lon = src.transform.c + (np.arange(nw) + 0.5) * 0.5
            lat = src.transform.f - (np.arange(nh) + 0.5) * 0.5
            for label, mask, dest in [
                ("urban", agg > 50000, points),
                ("rural", (agg > 1000) & (agg <= 50000), rural),
            ]:
                rr, cc = np.nonzero(mask)
                dest.extend(
                    {
                        "source_country": c,
                        "lon": float(lon[j]),
                        "lat": float(lat[i]),
                        "population": float(agg[i, j]),
                        "stratum": label,
                    }
                    for i, j in zip(rr, cc)
                )
            sources.append(
                {
                    "country": c,
                    "iso3": iso,
                    "path": str(path),
                    "sha256": r.worldpop_sha256,
                    "method": method,
                    "coarse_rows": nh,
                    "coarse_columns": nw,
                    "scale": scale,
                    "urban_cells": int((agg > 50000).sum()),
                    "rural_eligible_cells": int(((agg > 1000) & (agg <= 50000)).sum()),
                    "coordinate_rule": "original fixed 0.5 degree centres from source origin",
                }
            )
        print(
            "WORLDPOP_AGGREGATED",
            c,
            sources[-1]["urban_cells"],
            sources[-1]["rural_eligible_cells"],
            flush=True,
        )
    require((len(sources) == 49), ("Validation failed in worldpop_study49.py:106"))
    if len(rural) > 3000:
        w = np.array([x["population"] for x in rural])
        ix = np.random.default_rng(42).choice(
            len(rural), 3000, replace=False, p=w / w.sum()
        )
        rural = [rural[i] for i in ix]
    points.extend(rural)
    p = pd.DataFrame(points)
    distance, idx = tree.query(p[["lon", "lat"]].to_numpy())
    p["snap_deg"] = distance
    p["node"] = node.node.to_numpy()[idx]
    p["accepted"] = distance <= 0.5
    accepted = p.loc[p.accepted]
    pop = {}
    coords = {}
    for r in accepted.itertuples(index=False):
        sn = int(r.node)
        pop[sn] = pop.get(sn, 0.0) + r.population
        if r.stratum == "urban" or sn not in coords:
            coords[sn] = (r.lon, r.lat)
    country_by_node = node.set_index("node").country
    records = [
        {
            "demand_id": i,
            "node": sn,
            "population": value,
            "lon": coords[sn][0],
            "lat": coords[sn][1],
            "graph_country": country_by_node.at[sn],
        }
        for i, (sn, value) in enumerate(pop.items())
    ]
    out = root / "results/worldpop_demand"
    require_path(out).mkdir(exist_ok=True)
    d = pd.DataFrame(records)
    d.to_parquet(out / "demand_nodes.parquet", index=False, compression="zstd")
    p.to_csv(out / "selected_grid_cell_snap_ledger.csv", index=False)
    p.groupby(["source_country", "stratum", "accepted"], as_index=False).agg(
        grid_cells=("population", "size"), population_weight=("population", "sum")
    ).to_csv(out / "country_demand_population_ledger.csv", index=False)
    write(
        out / "demand_manifest.json",
        {
            "status": "PASS",
            "source_countries": 49,
            "sources": sources,
            "demand_nodes": len(d),
            "represented_population_weight": float(d.population.sum()),
            "coarse_cell_urban_threshold": 50000,
            "coarse_cell_rural_threshold": 1000,
            "rural_pps_sample": len(rural),
            "rural_seed": 42,
            "snap_max_deg": 0.5,
            "source_code_sha256": sha(original),
            "population_target": "Original coarse-cell urban plus PPS rural demand weights, without Horvitz-Thompson expansion; not the full strict-boundary healthcare population",
            "unaccepted_points": int((~p.accepted).sum()),
            "continental_lcc_graph_scope": "See worldpop_graph/country_lcc_scope.csv; countries without LCC-near demand remain explicitly absent from this objective",
        },
    )
    blocks = math.ceil(len(d) / contract(root)["ni_sources_per_task"])
    write(
        root / "config/ni_source_blocks.json",
        {
            "source_count": len(d),
            "block_size": contract(root)["ni_sources_per_task"],
            "blocks": blocks,
        },
    )
    print("WORLDPOP_DEMAND_READY", len(d), "NI_BLOCKS", blocks, flush=True)


def reduce_scores(root):
    gdir = root / "results/worldpop_graph"
    blocks = json.loads((root / "config/ni_source_blocks.json").read_text())["blocks"]
    demand_table = pd.read_parquet(
        root / "results/worldpop_demand/demand_nodes.parquet"
    )
    nd = len(demand_table)
    ids = np.load(gdir / "normal_projection_road_index.npy")
    ni = np.zeros(len(ids))
    objective = []
    origin = []
    normal = np.lib.format.open_memmap(
        gdir / "normal_demand_distances.npy",
        mode="w+",
        dtype=np.float64,
        shape=(nd, nd),
    )
    stress = np.lib.format.open_memmap(
        gdir / "stress_demand_distances.npy",
        mode="w+",
        dtype=np.float64,
        shape=(nd, nd),
    )
    for i in range(blocks):
        p = root / "results/ni_parts" / ("part_" + str(i))
        m = json.loads((p / "manifest.json").read_text())
        require(
            (m["status"] == "PASS"), ("Validation failed in worldpop_study49.py:129")
        )
        a = pd.read_parquet(p / "ni.parquet")
        np.add.at(ni, a.projection_edge_id.to_numpy(dtype=np.int64), a.NI.to_numpy())
        objective.append(pd.read_csv(p / "baseline_source_objectives.csv"))
        origin.append(pd.read_csv(p / "baseline_origin_metrics.csv"))
        lo, hi = m["source_start"], m["source_end"]
        normal[lo:hi] = np.load(p / "normal_demand_distances.npy")
        stress[lo:hi] = np.load(p / "stress_demand_distances.npy")
    normal.flush()
    stress.flush()
    source = pd.concat(objective, ignore_index=True).sort_values("source_index")
    require(
        (np.array_equal(source.source_index, np.arange(nd))),
        ("Validation failed in worldpop_study49.py:133"),
    )
    origin = pd.concat(origin, ignore_index=True).sort_values("source_index")
    origin = demand_table.merge(
        origin, left_on="demand_id", right_on="source_index", validate="one_to_one"
    )
    out = root / "results/scores"
    require_path(out).mkdir(exist_ok=True)
    source.to_csv(out / "baseline_source_objectives.csv", index=False)
    origin.to_csv(out / "baseline_origin_metrics.csv", index=False)
    roads = pd.read_parquet(gdir / "physical_roads.parquet")
    roads["NI"] = 0.0
    roads.loc[ids, "NI"] = ni
    ratio = np.divide(
        roads.w1, roads.w0, out=np.ones(len(roads)), where=roads.w0.to_numpy() > 0
    )
    roads["CV"] = np.where(roads.synthetic, 0.0, np.maximum(ratio - 1, 0.0))
    roads["combined"] = (
        roads.NI / roads.NI.max() if roads.NI.max() > 0 else roads.NI
    ) * (roads.CV / roads.CV.max() if roads.CV.max() > 0 else roads.CV)
    roads["candidate"] = (roads.CV > 0.02) & ~roads.synthetic
    roads.to_parquet(
        out / "physical_road_scores.parquet", index=False, compression="zstd"
    )
    roads.loc[roads.candidate].groupby("country", as_index=False).agg(
        length_km=("length_km", "sum"), candidate_roads=("road_id", "size")
    ).to_parquet(out / "candidate_summary.parquet", index=False, compression="zstd")
    a0 = math.fsum(source.A_normal_partial)
    a1 = math.fsum(source.A_extreme_partial)
    loss = math.fsum(source.stable_loss_partial)
    severe = extreme = 0
    for i in range(nd):
        keep = (np.arange(nd) > i) & np.isfinite(normal[i]) & (normal[i] > 0)
        cv = stress[i, keep] / normal[i, keep] - 1
        severe += int((cv >= 0.5).sum())
        extreme += int((cv >= 1).sum())
    graphmeta = json.loads((gdir / "graph_manifest.json").read_text())
    write(
        out / "baseline.json",
        {
            "A_normal": a0,
            "A_extreme": a1,
            "recovery_denominator": loss,
            "direct_subtraction_denominator_diagnostic": a0 - a1,
            "stable_denominator_definition": "sum over identical i<j demand pairs of pop_i*pop_j*(t_pressure-t_normal)/(t_normal*t_pressure), algebraically A_normal-A_pressure; compensated source sum",
            "n_valid_od": int(source.n_valid_od.sum()),
            "demand_node_count": nd,
            "demand_type": "original stratified WorldPop grid on continental baseline LCC",
            "source_country_count": 49,
            "effective_graph_countries": graphmeta["intervention_countries"],
            "n_candidates": int(roads.candidate.sum()),
            "candidate_definition": "physical source road IDs with CV>0.02 within baseline continental LCC; synthetic connections excluded",
            "NI_definition": "sum pop_i*pop_j/t_normal^2 along one deterministic sorted-CSR predecessor path; source blocks exactly reduced",
            "accessibility_definition": "sum over i<j pop_i*pop_j/t, alpha1; positive finite times<1e8h",
            "severe_pairs_before": severe,
            "extreme_pairs_before": extreme,
            "minimum_positive_OD_hours": float(source.min_positive_normal_h.min()),
            "fixed_topology": True,
            "source_sha256": sha(__file__),
        },
    )
    print("WORLDPOP_SCORES_READY", nd, int(roads.candidate.sum()), loss, flush=True)


def plan_selections(root):
    ct = contract(root)
    scored = pd.read_parquet(root / "results/scores/physical_road_scores.parquet")
    scored["road_graph_index"] = np.arange(len(scored), dtype=np.int64)
    pool = scored.loc[scored.candidate].sort_values("road_id", kind="stable").copy()
    del scored
    ranked = {
        s: pool.sort_values(
            [col, "road_id"], ascending=[False, True], kind="stable"
        ).road_id.tolist()
        for s, col in [("combined", "combined"), ("NI", "NI"), ("CV", "CV")]
    }
    lookup = pool.set_index("road_id")
    pairid = np.load(root / "results/worldpop_graph/road_pair_index.npy", mmap_mode="r")
    positions = np.load(
        root / "results/worldpop_graph/pair_csr_positions.npy", mmap_mode="r"
    )
    out = root / "results/selection_catalog"
    require_path(out).mkdir(exist_ok=True)
    planned = root / "results/planned_selections"
    require_path(planned).mkdir(exist_ok=True)
    tasks = []
    frames = []
    for fraction in ct["fractions"]:
        strategies = [(s, 0) for s in ["combined", "NI", "CV"]]
        nrandom = (
            1
            if fraction == 0
            else (
                ct["random_repetitions_primary"]
                if fraction in ct["primary_random_fractions"]
                else ct["random_repetitions_other"]
            )
        )
        strategies += [("random", seed) for seed in range(nrandom)]
        for strategy, seed in strategies:
            n = int(round(fraction * len(pool)))
            selected = (
                pool.iloc[
                    np.random.default_rng(seed).choice(len(pool), n, replace=False)
                ].road_id.tolist()
                if strategy == "random"
                else ranked[strategy][:n]
            )
            t = lookup.loc[selected].reset_index()
            ix = t.road_graph_index.to_numpy(dtype=np.int64)
            pos = positions[pairid[ix]]
            t["csr_forward_position"] = pos[:, 0]
            t["csr_reverse_position"] = pos[:, 1]
            index = len(tasks)
            t[
                [
                    "road_id",
                    "w0",
                    "length_km",
                    "country",
                    "csr_forward_position",
                    "csr_reverse_position",
                ]
            ].to_parquet(
                planned / ("task_" + str(index) + ".parquet"),
                index=False,
                compression="zstd",
            )
            digest = hashlib.sha256("\n".join(sorted(selected)).encode()).hexdigest()
            tasks.append(
                {
                    "task_index": index,
                    "strategy": strategy,
                    "fraction": fraction,
                    "seed": seed,
                    "n_roads": n,
                    "selection_sha256": digest,
                }
            )
            f = t[["road_id", "country", "length_km"]].copy()
            f["strategy"] = strategy
            f["fraction"] = fraction
            f["seed"] = seed
            frames.append(f)
    require(
        (len(tasks) == ct["expected_intervention_trials"]),
        ("Validation failed in worldpop_study49.py:171"),
    )
    pd.DataFrame(tasks).to_csv(out / "trials.csv", index=False)
    allselected = pd.concat(frames, ignore_index=True)
    for r in registry(root):
        allselected.loc[allselected.country == r["speed_country"]].to_parquet(
            out / (r["speed_country"] + ".parquet"), index=False, compression="zstd"
        )
    write(root / "config/trial_tasks.json", tasks)
    write(
        out / "manifest.json",
        {
            "status": "PASS",
            "trial_count": len(tasks),
            "candidate_count": len(pool),
            "scores_sha256": sha(root / "results/scores/physical_road_scores.parquet"),
            "selection_definition": "same physical LCC candidate pool and deterministic road_id ties; independent recorded random seeds per budget",
            "random_repetitions_primary": 200,
            "random_repetitions_other": 5,
            "zero_budget": "analytic empty selections, one record per strategy",
        },
    )


def trial(root, index):
    ct = contract(root)
    tasks = json.loads((root / "config/trial_tasks.json").read_text())
    t = tasks[index]
    plan = pd.read_parquet(
        root / "results/planned_selections" / ("task_" + str(index) + ".parquet")
    )
    graph = load_npz(root / "results/worldpop_graph/stress_csr.npz")
    positions = np.r_[
        plan.csr_forward_position.to_numpy(), plan.csr_reverse_position.to_numpy()
    ]
    weights = np.r_[plan.w0.to_numpy(), plan.w0.to_numpy()]
    if len(plan):
        np.minimum.at(graph.data, positions, weights)
    demand_table = pd.read_parquet(
        root / "results/worldpop_demand/demand_nodes.parquet"
    )
    nodes = demand_table.node.to_numpy(dtype=np.int32)
    pop = demand_table.population.to_numpy()
    n = len(nodes)
    d0 = np.load(
        root / "results/worldpop_graph/normal_demand_distances.npy", mmap_mode="r"
    )
    d1 = np.load(
        root / "results/worldpop_graph/stress_demand_distances.npy", mmap_mode="r"
    )
    base = json.loads((root / "results/scores/baseline.json").read_text())
    before = pd.read_csv(root / "results/scores/baseline_origin_metrics.csv")
    a_parts = []
    gain_parts = []
    origins = []
    severe = extreme = 0
    for i in range(n):
        dist = (
            dijkstra(graph, directed=False, indices=int(nodes[i]))[nodes]
            if len(plan)
            else d1[i]
        )
        keep = (np.arange(n) > i) & np.isfinite(d0[i]) & (d0[i] > 0) & (d0[i] < 1e8)
        require(
            (np.all(np.isfinite(dist[keep])) and np.all(dist[keep] > 0)),
            ("Validation failed in worldpop_study49.py:188"),
        )
        require(
            (np.all(dist[keep] <= d1[i, keep] + 1e-8 * np.maximum(1.0, d1[i, keep]))),
            ("Validation failed in worldpop_study49.py:189"),
        )
        a_parts.append(float(np.sum(pop[i] * pop[keep] / dist[keep])))
        gain_parts.append(
            float(
                np.sum(
                    pop[i]
                    * pop[keep]
                    * (d1[i, keep] - dist[keep])
                    / (d1[i, keep] * dist[keep])
                )
            )
        )
        cv = dist[keep] / d0[i, keep] - 1
        severe += int((cv >= 0.5).sum())
        extreme += int((cv >= 1).sum())
        allok = np.isfinite(dist) & (dist > 0) & (dist < 1e8)
        value = float(np.sum(pop[allok] / dist[allok]))
        normal = float(before.iloc[i].gravity_normal)
        pressure = float(before.iloc[i].gravity_extreme)
        loss = (normal - pressure) / normal if normal > 0 else np.nan
        recovery = (value - pressure) / normal if normal > 0 else np.nan
        neighbours = int(((dist > 0) & (dist < 1)).sum())
        bn = int(before.iloc[i].neighbours_1h_normal)
        bp = int(before.iloc[i].neighbours_1h_extreme)
        origins.append(
            {
                "demand_id": i,
                "node": int(nodes[i]),
                "lon": demand_table.iloc[i].lon,
                "lat": demand_table.iloc[i].lat,
                "graph_country": demand_table.iloc[i].graph_country,
                "population_weight": pop[i],
                "gravity_normal_people_per_h": normal,
                "gravity_pressure_people_per_h": pressure,
                "gravity_restored_people_per_h": value,
                "climate_loss_fraction": loss,
                "climate_loss_percentage_points": 100 * loss,
                "paving_gain_fraction_of_normal": recovery,
                "paving_gain_percentage_points": 100 * recovery,
                "population_times_climate_loss_fraction": pop[i] * loss,
                "population_times_climate_loss_percentage_points": 100 * pop[i] * loss,
                "population_times_paving_gain_fraction": pop[i] * recovery,
                "population_times_paving_gain_percentage_points": 100
                * pop[i]
                * recovery,
                "neighbours_1h_normal": bn,
                "neighbours_1h_pressure": bp,
                "neighbours_1h_restored": neighbours,
                "lost_any_neighbour_before": bp < bn,
                "regained_any_among_original_loss": bp < bn and neighbours > bp,
                "fully_restored_neighbours_among_original_loss": bp < bn
                and neighbours >= bn,
                "still_below_baseline_neighbour_count": neighbours < bn,
            }
        )
        if i % 100 == 0:
            print("WORLDPOP_TRIAL_SOURCE", index, i + 1, n, flush=True)
    value = math.fsum(a_parts)
    gain = math.fsum(gain_parts)
    denom = base["recovery_denominator"]
    total_length = (
        float(
            pd.read_parquet(
                root / "results/scores/candidate_summary.parquet"
            ).length_km.sum()
        )
        if (root / "results/scores/candidate_summary.parquet").exists()
        else None
    )
    length = plan.length_km
    record = {
        **t,
        "A_normal": base["A_normal"],
        "A_extreme": base["A_extreme"],
        "A_restored": value,
        "recovery_numerator": gain,
        "recovery_denominator": denom,
        "recovery": gain / denom if denom > 1e-12 else None,
        "direct_subtraction_numerator_diagnostic": value - base["A_extreme"],
        "n_valid_od": base["n_valid_od"],
        "n_candidates": base["n_candidates"],
        "total_length_km": float(length.sum()),
        "mean_length_km": float(length.mean()) if len(length) else 0.0,
        "median_length_km": float(length.median()) if len(length) else 0.0,
        "candidate_length_fraction": (
            float(length.sum()) / total_length if total_length else None
        ),
        "severe_pairs_after": severe,
        "extreme_pairs_after": extreme,
        "demand_node_count": n,
        "objective_scope": "stratified WorldPop demand on continental LCC; separate from83city OD",
        "summation": "stable pairwise difference and compensated source sum",
    }
    out = root / "results/trials" / ("task_" + str(index)) / ("trial_" + str(t["seed"]))
    require_path(out).mkdir(parents=True, exist_ok=True)
    pd.DataFrame([record]).to_csv(out / "recovery.csv", index=False)
    plan[["road_id"]].to_parquet(
        out / "selected_physical_roads.parquet", index=False, compression="zstd"
    )
    pd.DataFrame(origins).to_parquet(
        out / "demand_origin_metrics.parquet", index=False, compression="zstd"
    )
    write(
        out / "manifest.json",
        {
            "status": "PASS",
            "source_sha256": sha(__file__),
            "demand_manifest_sha256": sha(
                root / "results/worldpop_demand/demand_manifest.json"
            ),
            "selection_sha256": t["selection_sha256"],
            "outputs": {
                p.name: sha(p)
                for p in out.iterdir()
                if p.is_file() and p.name != "manifest.json"
            },
        },
    )


def ni_function(root):
    lib = ctypes.CDLL(str(root / "code/build/libweighted_tree_ni.so"))
    f = lib.accumulate_tree
    i = ctypes.POINTER(ctypes.c_int32)
    d = ctypes.POINTER(ctypes.c_double)
    f.argtypes = [ctypes.c_int, i, i, i, i, i, d, ctypes.c_int, d]
    f.restype = ctypes.c_int
    return f


def score_part(root, index):
    gdir = root / "results/worldpop_graph"
    g0 = load_npz(gdir / "normal_csr.npz")
    g1 = load_npz(gdir / "stress_csr.npz")
    edgeids = np.load(gdir / "normal_csr_edge_id.npy")
    d = pd.read_parquet(root / "results/worldpop_demand/demand_nodes.parquet")
    nodes = d.node.to_numpy(dtype=np.int32)
    pop = d.population.to_numpy()
    size = contract(root)["ni_sources_per_task"]
    start = index * size
    end = min(len(d), (index + 1) * size)
    require((start < len(d)), ("Validation failed in worldpop_study49.py:212"))
    scores = np.zeros(int(edgeids.max()) + 1)
    f = ni_function(root)
    ptr = lambda x, t: x.ctypes.data_as(ctypes.POINTER(t))
    records = []
    origin = []
    normal_rows = []
    stress_rows = []
    for k in range(start, end):
        dist, pred = dijkstra(
            g0, directed=False, indices=int(nodes[k]), return_predecessors=True
        )
        base = dist[nodes]
        pressure = dijkstra(g1, directed=False, indices=int(nodes[k]))[nodes]
        target = np.arange(len(d)) > k
        ok = target & np.isfinite(base) & (base > 0) & (base < 1e8)
        ok1 = target & np.isfinite(pressure) & (pressure > 0) & (pressure < 1e8)
        require(
            (np.array_equal(ok, ok1)), ("Validation failed in worldpop_study49.py:217")
        )
        targets = np.ascontiguousarray(nodes[ok], dtype=np.int32)
        weight = np.ascontiguousarray(
            pop[k] * pop[ok] / base[ok] ** 2, dtype=np.float64
        )
        status = f(
            g0.shape[0],
            ptr(pred, ctypes.c_int32),
            ptr(g0.indptr, ctypes.c_int32),
            ptr(g0.indices, ctypes.c_int32),
            ptr(edgeids, ctypes.c_int32),
            ptr(targets, ctypes.c_int32),
            ptr(weight, ctypes.c_double),
            len(targets),
            ptr(scores, ctypes.c_double),
        )
        require((status == 0), (status))
        records.append(
            {
                "source_index": k,
                "A_normal_partial": float(np.sum(pop[k] * pop[ok] / base[ok])),
                "A_extreme_partial": float(np.sum(pop[k] * pop[ok1] / pressure[ok1])),
                "stable_loss_partial": float(
                    np.sum(
                        pop[k]
                        * pop[ok]
                        * (pressure[ok] - base[ok])
                        / (base[ok] * pressure[ok])
                    )
                ),
                "n_valid_od": int(ok.sum()),
                "min_positive_normal_h": float(base[ok].min()) if ok.any() else None,
            }
        )
        normal_rows.append(base)
        stress_rows.append(pressure)
        every = np.isfinite(base) & (base > 0) & (base < 1e8)
        every1 = np.isfinite(pressure) & (pressure > 0) & (pressure < 1e8)
        origin.append(
            {
                "source_index": k,
                "gravity_normal": float(np.sum(pop[every] / base[every])),
                "gravity_extreme": float(np.sum(pop[every1] / pressure[every1])),
                "neighbours_1h_normal": int(((base > 0) & (base < 1)).sum()),
                "neighbours_1h_extreme": int(((pressure > 0) & (pressure < 1)).sum()),
            }
        )
        if (k - start) % 10 == 0:
            print("WORLDPOP_NI_SOURCE", k + 1, len(d), flush=True)
    out = root / "results/ni_parts" / ("part_" + str(index))
    require_path(out).mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {"projection_edge_id": np.flatnonzero(scores), "NI": scores[scores != 0]}
    ).to_parquet(out / "ni.parquet", index=False, compression="zstd")
    pd.DataFrame(records).to_csv(out / "baseline_source_objectives.csv", index=False)
    pd.DataFrame(origin).to_csv(out / "baseline_origin_metrics.csv", index=False)
    np.save(out / "normal_demand_distances.npy", np.asarray(normal_rows))
    np.save(out / "stress_demand_distances.npy", np.asarray(stress_rows))
    write(
        out / "manifest.json",
        {
            "status": "PASS",
            "source_start": start,
            "source_end": end,
            "source_count": len(d),
            "NI_definition": "sum pop_i*pop_j / normal_hours^2 along one sorted-CSR predecessor path, i<j",
            "source_sha256": sha(__file__),
        },
    )


def geometry(root, index):
    """Reuse verified source WKB, derive hashes for this population-based selection."""
    import shapely
    from hpc.selection_geometry49 import geometry_keys

    c = registry(root)[index]["speed_country"]
    aux = Path(contract(root)["regional_source_root"])
    source = aux / "results/road_geometries" / (c + ".parquet")
    meta = json.loads((aux / "results/selection_geometry" / (c + ".json")).read_text())
    require(
        (
            meta["status"] == "PASS"
            and sha(source) == meta["all_geometry_parquet_sha256"]
        ),
        ("Validation failed in worldpop_study49.py:237"),
    )
    raw = pd.read_parquet(source)
    require(
        (
            len(raw) == meta["all_eligible_graph_road_geometries"]
            and not raw.road_id.duplicated().any()
        ),
        ("Validation failed in worldpop_study49.py:238"),
    )
    dest = root / "results/road_geometries"
    require_path(dest).mkdir(exist_ok=True)
    if not (dest / source.name).exists():
        os.link(source, dest / source.name)
    selected = pd.read_parquet(
        root / "results/selection_catalog" / (c + ".parquet"), columns=["road_id"]
    ).drop_duplicates()
    rows = raw.loc[raw.road_id.isin(selected.road_id)]
    require(
        (set(rows.road_id) == set(selected.road_id)),
        ("Validation failed in worldpop_study49.py:242"),
    )
    keys = (
        geometry_keys(shapely.from_wkb(rows.geometry_wkb.to_numpy()))
        if len(rows)
        else []
    )
    out = root / "results/selection_geometry"
    require_path(out).mkdir(exist_ok=True)
    pd.DataFrame(
        {"road_id": rows.road_id.to_numpy(), "geometry_sha256": keys}
    ).to_parquet(out / (c + ".parquet"), index=False, compression="zstd")
    write(
        out / (c + ".json"),
        {
            "status": "PASS",
            "country": c,
            "selected_distinct_source_roads": len(rows),
            "all_eligible_graph_road_geometries": len(raw),
            "all_geometry_parquet_sha256": sha(source),
            "source_shapefile_sha256": meta["source_shapefile_sha256"],
            "geometry_crs": "EPSG:4326",
            "definition": "Exact normalized 2D WKB whole-feature deduplication, not geometric union or construction cost",
            "source_sha256": sha(__file__),
        },
    )


def future(root, index):
    from hpc.remaining49_pipeline import invoke

    invoke(
        "-m",
        "hpc.future_physical_rankings",
        "--baseline",
        root / "results/scores/physical_road_scores.parquet",
        "--speed-root",
        root / "inputs/speed",
        "--registry",
        root / "config/registry.csv",
        "--climate-registry",
        root / "config/climate_registry.json",
        "--scenario-index",
        index,
        "--output",
        root / "results/future" / ("task_" + str(index)),
        "--top-fractions",
        *contract(root)["future_top_fractions"],
    )


def selected_geometry_bundle(root):
    out = root / "results/selected_road_geometries"
    require_path(out).mkdir(exist_ok=True)
    sources = []
    for r in registry(root):
        c = r["speed_country"]
        meta = json.loads(
            (root / "results/selection_geometry" / (c + ".json")).read_text()
        )
        p = root / "results/road_geometries" / (c + ".parquet")
        require(
            (
                meta["status"] == "PASS"
                and sha(p) == meta["all_geometry_parquet_sha256"]
            ),
            ("Validation failed in worldpop_study49.py:256"),
        )
        ids = pd.read_parquet(
            root / "results/selection_catalog" / (c + ".parquet"), columns=["road_id"]
        ).road_id.drop_duplicates()
        allrows = pd.read_parquet(p)
        selected = allrows.loc[allrows.road_id.isin(ids)]
        require(
            (len(selected) == len(ids) and set(selected.road_id) == set(ids)),
            ("Validation failed in worldpop_study49.py:259"),
        )
        dest = out / (c + ".parquet")
        selected.to_parquet(dest, index=False, compression="zstd")
        sources.append(
            {
                "country": c,
                "all_graph_geometry_rows": len(allrows),
                "selected_union_rows": len(selected),
                "all_geometry_cache_sha256": meta["all_geometry_parquet_sha256"],
                "source_shapefile_sha256": meta["source_shapefile_sha256"],
                "selected_parquet_sha256": sha(dest),
                "selected_parquet_bytes": dest.stat().st_size,
                "all_geometry_cache_bytes": p.stat().st_size,
            }
        )
        print("SELECTED_GEOMETRY_BUNDLE", c, len(selected), flush=True)
    write(
        out / "manifest.json",
        {
            "status": "PASS",
            "country_count": 49,
            "geometry_crs": "EPSG:4326",
            "coverage": "Union of every actually selected source road ID across all506trials, with complete original2D source feature geometry",
            "base_geometry_reference": "Previously archived original49country road shapefiles and source SHA; full all49cache is excluded from this final archive to avoid duplicating unchanged raw inputs",
            "sources": sources,
        },
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--stage", required=True)
    p.add_argument("--index", type=int, default=0)
    a = p.parse_args()
    key = a.stage + (
        "_" + str(a.index)
        if a.stage
        in [
            "score_part",
            "trial",
            "health_intervention",
            "future",
            "geometry",
            "pooled_part",
        ]
        else ""
    )
    record = {
        "stage": a.stage,
        "index": a.index,
        "status": "RUNNING",
        "started_at": now(),
        "host": os.environ.get("AFRICA_RUN_HOST_LABEL", "<RUN_HOST>"),
        "pbs_job_id": os.environ.get("PBS_JOBID"),
        "source_sha256": sha(__file__),
    }
    write(a.root / "status" / (key + ".json"), record)
    try:
        if a.stage == "graph":
            graph_inputs(a.root)
        elif a.stage == "demand":
            demand(a.root)
        elif a.stage == "score_part":
            score_part(a.root, a.index)
        elif a.stage == "reduce_scores":
            reduce_scores(a.root)
        elif a.stage == "catalog":
            plan_selections(a.root)
        elif a.stage == "trial":
            trial(a.root, a.index)
        elif a.stage == "future":
            future(a.root, a.index)
        elif a.stage == "geometry":
            geometry(a.root, a.index)
        elif a.stage == "selected_geometry_bundle":
            selected_geometry_bundle(a.root)
        elif a.stage == "health_intervention":
            from hpc.health_intervention49 import run

            run(a.root, registry(a.root)[a.index]["speed_country"])
        elif a.stage == "summary":
            from hpc.remaining49_summary import summarize

            summarize(a.root)
        elif a.stage == "pooled_part":
            from hpc.health_intervention_pooled49 import compute

            out = a.root / "results/pooled_health_parts" / ("part_" + str(a.index))
            require_path(out).mkdir(parents=True, exist_ok=True)
            compute(a.root, out, a.index * 32, (a.index + 1) * 32)
        else:
            raise ValueError(a.stage)
    except BaseException as e:
        record.update(
            status="FAILED",
            finished_at=now(),
            error=str(e),
            traceback=traceback.format_exc(),
        )
        write(a.root / "status" / (key + ".json"), record)
        raise
    record.update(status="PASS", finished_at=now())
    write(a.root / "status" / (key + ".json"), record)


if __name__ == "__main__":
    main()
