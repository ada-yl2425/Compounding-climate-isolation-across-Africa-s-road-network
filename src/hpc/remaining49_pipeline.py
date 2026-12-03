"""Resume the reviewer computations with the verified 44 + repaired five inputs."""

from recalc.paths import require_path

from recalc.validation import require

from recalc.paths import HPC_ROOT
from pathlib import Path
import argparse, csv, datetime as dt, hashlib, json, os, shutil, subprocess, sys, tarfile, traceback

FIVE = {"Congo", "Gambia", "IvoryCoast", "Swaziland", "Tanzania"}
SHARED = HPC_ROOT


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def write(p, d):
    p = Path(p)
    require_path(p.parent).mkdir(parents=True, exist_ok=True)
    q = p.with_name(p.name + ".tmp")
    q.write_text(json.dumps(d, indent=2) + "\n")
    q.replace(p)


def invoke(*a):
    subprocess.run([sys.executable, *map(str, a)], check=True)


def registry(root):
    return list(csv.DictReader((root / "config/registry.csv").open()))


def restore(archive, requests):
    """Stream only explicitly named members and verify against prior inventories."""
    proc = subprocess.Popen(["zstd", "-dc", str(archive)], stdout=subprocess.PIPE)
    found = set()
    with tarfile.open(fileobj=proc.stdout, mode="r|") as t:
        for member in t:
            if member.name not in requests:
                continue
            dest, expected = requests[member.name]
            require_path(dest.parent).mkdir(parents=True, exist_ok=True)
            with t.extractfile(member) as src, dest.open("wb") as out:
                shutil.copyfileobj(src, out)
            require((sha(dest) == expected), (member.name))
            found.add(member.name)
    proc.stdout.close()
    require((proc.wait() == 0), ("Validation failed in remaining49_pipeline.py:34"))
    require((found == set(requests)), (sorted(set(requests) - found)))


def preflight(root):
    import pandas as pd
    from scipy.spatial import cKDTree
    from hpc.pan_africa_route_gate import validate_paper_od_nodes
    import zipfile, io

    entries = registry(root)
    require((len(entries) == 49), ("Validation failed in remaining49_pipeline.py:42"))
    countries = {r["speed_country"] for r in entries}
    require(
        (len(countries) == 49 and FIVE < countries),
        ("Validation failed in remaining49_pipeline.py:43"),
    )
    versions = {}
    node_parts = []
    for r in entries:
        c = r["speed_country"]
        source = SHARED / ("five-repair-20261030" if c in FIVE else "scope44-20261030")
        part = source / "network/results/partitions" / ("country=" + c)
        m = json.loads((part / "layer=africa/partition_manifest.json").read_text())
        require(
            (m["status"] == "PASS"), ("Validation failed in remaining49_pipeline.py:48")
        )
        target = root / "inputs/partitions" / ("country=" + c)
        require_path(target.parent).mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.symlink_to(part, target_is_directory=True)
        for name in ["physical_roads.parquet", "nodes.parquet"]:
            require(
                (sha(part / "layer=africa" / name) == m["outputs"][name]),
                ("Validation failed in remaining49_pipeline.py:52"),
            )
        speed = (
            SHARED / "five-repair-20261030/speed/results/countries"
            if c in FIVE
            else SHARED / "terrain-speed-20261028/results/countries"
        ) / r["archive_country"]
        dest = root / "inputs/speed" / r["archive_country"]
        require_path(dest.parent).mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.symlink_to(speed, target_is_directory=True)
        scenarios = json.loads((root / "config/climate_registry.json").read_text())[
            "scenarios"
        ]
        for s in scenarios:
            require(
                ((speed / s["label"] / "speed.parquet").is_file()),
                ("Validation failed in remaining49_pipeline.py:57"),
            )
        n = pd.read_parquet(part / "layer=africa/nodes.parquet")
        mask = (
            ((n.lon - n.lon.min()) < 0.5)
            | ((n.lon.max() - n.lon) < 0.5)
            | ((n.lat - n.lat.min()) < 0.5)
            | ((n.lat.max() - n.lat) < 0.5)
        )
        node_parts.append((c, n.loc[mask, ["lon", "lat"]].to_numpy()))
        versions[c] = {
            "manifest_sha256": sha(part / "layer=africa/partition_manifest.json"),
            "physical_roads": m["n_physical_roads"],
            "nodes": m["n_nodes"],
        }
        print("PARTITION_VERIFIED", c, m["n_physical_roads"], m["n_nodes"], flush=True)
    with zipfile.ZipFile(root / "inputs/africa_layer.zip") as z:
        od = pd.read_csv(io.BytesIO(z.read("africa_layer/africa_nodes.csv")))
    validate_paper_od_nodes(od, countries)
    connectors = 0
    for i, (c, a) in enumerate(node_parts[:-1]):
        tree = cKDTree(a)
        for d, b in node_parts[i + 1 :]:
            import numpy as np

            gap = np.maximum(0, np.maximum(a.min(0) - b.max(0), b.min(0) - a.max(0)))
            if np.linalg.norm(gap) <= 0.2:
                count = int(tree.query_ball_point(b, 0.2, return_length=True).sum())
                connectors += count
                print("CONNECTOR_COUNT", c, d, count, flush=True)
    report = {
        "status": "PASS",
        "checked_at": now(),
        "countries": versions,
        "country_count": 49,
        "od_cities": 83,
        "exact_synthetic_connector_count": connectors,
        "original_connector_rule": "cross-country boundary candidate node pairs within 0.2 degrees; length=111*degree_distance; 40km/h; no border delay",
        "physical_roads": sum(x["physical_roads"] for x in versions.values()),
        "nodes": sum(x["nodes"] for x in versions.values()),
    }
    write(root / "input_gate.json", report)
    require(
        (connectors < 50_000_000),
        ("Connector density needs a streamed implementation before graph allocation"),
    )


def health_inputs(root):
    entries = registry(root)
    names = {r["speed_country"] for r in entries} - FIVE
    for kind, invname, archive in [
        (
            "health",
            "health44_inventory.csv",
            SHARED / "progress-snapshot-20261030/health48.tar.zst",
        ),
        (
            "network",
            "network_district44_inventory.csv",
            SHARED / "scope44-20261030/archives/network44/network_district44.tar.zst",
        ),
    ]:
        requests = {}
        for r in csv.DictReader((root / "config" / invname).open()):
            p = Path(r["path"])
            c = next(
                (v.split("=", 1)[1] for v in p.parts if v.startswith("country=")), None
            )
            if c not in names:
                continue
            wanted = (
                p.name
                in [
                    "node_accessibility.parquet",
                    "facility_assignment.parquet",
                    "health_metadata.json",
                    "health_summary.csv",
                ]
                if kind == "health"
                else p.name == "physical_roads.parquet" and "layer=country" in p.parts
            )
            if wanted:
                dest = root / "inputs" / kind / ("country=" + c) / p.name
                if dest.exists() and sha(dest) == r["sha256"]:
                    continue
                requests[r["path"]] = (dest, r["sha256"])
        if requests:
            restore(archive, requests)
    for c in FIVE:
        for kind, source in [
            (
                "health",
                SHARED / "five-repair-20261030/health/results" / ("country=" + c),
            ),
            (
                "network",
                SHARED
                / "five-repair-20261030/network/results/partitions"
                / ("country=" + c)
                / "layer=country",
            ),
        ]:
            d = root / "inputs" / kind / ("country=" + c)
            if not d.exists():
                d.symlink_to(source, target_is_directory=True)
    for r in entries:
        c = r["speed_country"]
        for name in [
            "node_accessibility.parquet",
            "facility_assignment.parquet",
            "health_summary.csv",
        ]:
            require(
                ((root / "inputs/health" / ("country=" + c) / name).is_file()),
                ((c, name)),
            )
        require(
            (
                (
                    root
                    / "inputs/network"
                    / ("country=" + c)
                    / "physical_roads.parquet"
                ).is_file()
            ),
            ("Validation failed in remaining49_pipeline.py:99"),
        )
    out = root / "archives/health_node_inputs49.tar.gz"
    require_path(out.parent).mkdir(exist_ok=True)
    members = {}
    with tarfile.open(out, "w:gz", compresslevel=3) as t:
        for r in entries:
            c = r["speed_country"]
            p = root / "inputs/health" / ("country=" + c) / "node_accessibility.parquet"
            t.add(p, arcname=c + "/node_accessibility.parquet", recursive=False)
            members[c + "/node_accessibility.parquet"] = sha(p)
    write(
        root / "archives/health_node_inputs49.manifest.json",
        {
            "status": "PASS",
            "bytes": out.stat().st_size,
            "sha256": sha(out),
            "countries": 49,
            "member_sha256": members,
            "purpose": "Local pooled-node statistics; corrected 44 plus repaired five, not an average of cohort TGRs",
        },
    )


def run(root, stage, index):
    if stage == "preflight":
        return preflight(root)
    if stage == "health_inputs":
        return health_inputs(root)
    require(
        (json.loads((root / "input_gate.json").read_text())["status"] == "PASS"),
        ("Validation failed in remaining49_pipeline.py:112"),
    )
    roads = root / "results/africa/physical_roads.parquet"
    cities = root / "results/africa/cities_snapped.parquet"
    scores = root / "results/scores/physical_road_scores.parquet"
    baseline = root / "results/scores/baseline.json"
    if stage == "merge":
        invoke(
            "-m",
            "hpc.network_batch",
            "merge",
            "--partition-root",
            root / "inputs/partitions",
            "--registry",
            root / "config/registry.csv",
            "--africa-nodes-zip",
            root / "inputs/africa_layer.zip",
            "--output-root",
            root / "results/africa",
            "--code-commit",
            sha(root / "code_snapshot.tar.gz"),
        )
    elif stage == "score":
        invoke(
            "-m",
            "hpc.physical_interventions",
            "score",
            "--roads",
            roads,
            "--cities",
            cities,
            "--output",
            root / "results/scores",
        )
    elif stage == "percolation":
        invoke(
            "-m",
            "hpc.physical_percolation",
            "--roads",
            roads,
            "--output",
            root / "results/percolation",
            "--scope",
            "49-country-regional",
            "--steps",
            50,
            "--sample-size",
            200,
        )
    elif stage == "future":
        invoke(
            "-m",
            "hpc.future_physical_rankings",
            "--baseline",
            scores,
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
        )
    elif stage == "trials":
        invoke(
            "-m",
            "hpc.physical_interventions",
            "evaluate-batch",
            "--roads",
            scores,
            "--cities",
            cities,
            "--baseline",
            baseline,
            "--task-table",
            root / "config/intervention_tasks.txt",
            "--task-index",
            index,
            "--output",
            root / "results/trials" / ("task_" + str(index)),
        )
    elif stage == "health_intervention":
        invoke(
            "-m",
            "hpc.health_intervention49",
            "--root",
            root,
            "--country",
            registry(root)[index]["speed_country"],
        )
    elif stage == "catalog":
        invoke("-m", "hpc.health_intervention49", "--root", root, "--build-catalog")
    elif stage == "geometry":
        invoke("-m", "hpc.selection_geometry49", "--root", root, "--index", index)
    elif stage == "summary":
        invoke("-m", "hpc.remaining49_summary", "--root", root)
    else:
        raise ValueError(stage)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--stage", required=True)
    p.add_argument("--index", type=int, default=0)
    a = p.parse_args()
    key = a.stage + (
        "_" + str(a.index)
        if a.stage in ["future", "trials", "health_intervention", "geometry"]
        else ""
    )
    record = {
        "stage": a.stage,
        "index": a.index,
        "status": "RUNNING",
        "started_at": now(),
        "pbs_job_id": os.environ.get("PBS_JOBID"),
        "host": os.environ.get("AFRICA_RUN_HOST_LABEL", "<RUN_HOST>"),
        "code_snapshot_sha256": sha(a.root / "code_snapshot.tar.gz"),
    }
    write(a.root / "status" / (key + ".json"), record)
    try:
        run(a.root, a.stage, a.index)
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
