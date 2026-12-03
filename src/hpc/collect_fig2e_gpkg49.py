"""Verify bulk map parts, rebuild the standalone GPKG, and verify a local archive copy."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
import shutil
import sqlite3

import pandas as pd
import pyogrio
import zstandard


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class PartsReader:
    """Read one compressed stream from verified bulk blocks without another copy."""

    def __init__(self, paths):
        self.paths = iter(paths)
        self.current = None
        self.digest = hashlib.sha256()
        self.bytes_read = 0

    def read(self, size):
        while True:
            if self.current is None:
                try:
                    self.current = next(self.paths).open("rb")
                except StopIteration:
                    return b""
            block = self.current.read(size)
            if block:
                self.digest.update(block)
                self.bytes_read += len(block)
                return block
            self.current.close()
            self.current = None


def run(args):
    prefix = "fig2e_map49_20261102"
    manifest_path = args.staging / (prefix + ".manifest.json")
    manifest = json.loads(manifest_path.read_text())
    require(
        (manifest["status"] == "PASS" and manifest["countries"] == 49),
        ("Validation failed in collect_fig2e_gpkg49.py:52"),
    )
    for item in manifest["parts"]:
        require(
            (
                Path(item["file"]).name == item["file"]
                and item["file"].startswith(prefix + ".gpkg.zst.part")
            ),
            ("Validation failed in collect_fig2e_gpkg49.py:54"),
        )
        p = args.staging / item["file"]
        require(
            (p.stat().st_size == item["bytes"] and sha(p) == item["sha256"]),
            (item["file"]),
        )
    for name, item in manifest["sidecars"].items():
        require(
            (Path(name).name == name and name.startswith(prefix + ".")),
            ("Validation failed in collect_fig2e_gpkg49.py:58"),
        )
        p = args.staging / name
        require(
            (p.stat().st_size == item["bytes"] and sha(p) == item["sha256"]), (name)
        )
    local = args.staging / "fig2_e.gpkg"
    source = PartsReader([args.staging / item["file"] for item in manifest["parts"]])
    with local.open("wb") as target:
        zstandard.ZstdDecompressor().copy_stream(source, target)
    require(
        (
            source.bytes_read == manifest["compressed_bytes"]
            and source.digest.hexdigest() == manifest["compressed_sha256"]
        ),
        ("Validation failed in collect_fig2e_gpkg49.py:65"),
    )
    require(
        (
            local.stat().st_size == manifest["gpkg_bytes"]
            and sha(local) == manifest["gpkg_sha256"]
        ),
        ("Validation failed in collect_fig2e_gpkg49.py:66"),
    )
    report_path = args.staging / (prefix + ".fig2_e.validation.json")
    report = json.loads(report_path.read_text())
    require(
        (report["status"] == "PASS" and report["roads"] == manifest["roads"]),
        ("Validation failed in collect_fig2e_gpkg49.py:69"),
    )
    info = pyogrio.read_info(local, layer="unpaved_delta_v")
    require(
        (info["features"] == manifest["roads"] and info["crs"] == "EPSG:4326"),
        ("Validation failed in collect_fig2e_gpkg49.py:71"),
    )
    with sqlite3.connect(local.as_uri() + "?mode=ro", uri=True) as c:
        require(
            (c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"),
            ("Validation failed in collect_fig2e_gpkg49.py:73"),
        )
        counts = dict(
            c.execute(
                "SELECT country,COUNT(*) FROM unpaved_delta_v GROUP BY country"
            ).fetchall()
        )
        require(
            (len(counts) == 49 and sum(counts.values()) == manifest["roads"]),
            ("Validation failed in collect_fig2e_gpkg49.py:75"),
        )
        require(
            (
                c.execute("SELECT COUNT(*) FROM rtree_unpaved_delta_v_geom").fetchone()[
                    0
                ]
                == manifest["roads"]
            ),
            ("Validation failed in collect_fig2e_gpkg49.py:76"),
        )
    c.close()
    summary_name = prefix + ".fig2_e_roads_country_summary.csv"
    summary = pd.read_csv(args.staging / summary_name)
    require(
        (counts == dict(zip(summary.country, summary.roads))),
        ("Validation failed in collect_fig2e_gpkg49.py:80"),
    )
    require(
        (int(summary.network_roads_ge_100m.sum()) == manifest["network_roads_ge_100m"]),
        ("Validation failed in collect_fig2e_gpkg49.py:81"),
    )
    require_path(args.folder).mkdir(parents=True, exist_ok=True)
    gpkg = args.folder / "fig2_e.gpkg"
    require(
        (not gpkg.exists()), ("Do not overwrite an existing map without inspection")
    )
    publishing = args.folder / ".fig2_e.gpkg.publishing"
    if local.stat().st_dev == args.folder.stat().st_dev:
        local.replace(publishing)
    else:
        shutil.copyfile(local, publishing)
    require(
        (sha(publishing) == manifest["gpkg_sha256"]),
        ("Validation failed in collect_fig2e_gpkg49.py:90"),
    )
    os.replace(publishing, gpkg)
    actual = pyogrio.read_info(gpkg, layer="unpaved_delta_v")
    require(
        (actual["features"] == manifest["roads"] and actual["crs"] == "EPSG:4326"),
        ("Validation failed in collect_fig2e_gpkg49.py:93"),
    )
    preview = pyogrio.read_dataframe(gpkg, layer="unpaved_delta_v", max_features=10)
    require(
        (len(preview) == 10 and preview.geometry.is_valid.all()),
        ("Validation failed in collect_fig2e_gpkg49.py:95"),
    )
    require(
        ((preview.delta_V_pct == preview.speed_loss_pct).all()),
        ("Validation failed in collect_fig2e_gpkg49.py:96"),
    )
    require(
        ((preview.speed_change_pct == -preview.speed_loss_pct).all()),
        ("Validation failed in collect_fig2e_gpkg49.py:97"),
    )
    proof = dict(
        report,
        local_file=str(gpkg),
        local_verified_at_utc=datetime.now(timezone.utc).isoformat(),
        compressed_parts_SHA256_verified=True,
        local_full_file_SHA256_verified=True,
        direct_iCloud_path_read_verified=True,
        local_49_country_counts_verified=True,
    )
    (args.folder / "fig2_e.validation.json").write_text(
        json.dumps(proof, ensure_ascii=False, indent=2) + "\n"
    )
    shutil.copyfile(
        args.staging / summary_name, args.folder / "fig2_e_roads_country_summary.csv"
    )
    meta = args.folder.parents[1] / "05_manifests/fig2e_gpkg_rebuild_20261102"
    require_path(meta).mkdir(exist_ok=True)
    shutil.copyfile(manifest_path, meta / "bulk_delivery_manifest.json")
    shutil.copyfile(report_path, meta / "remote_fig2_e.validation.json")
    shutil.copyfile(
        args.staging / (prefix + ".country_export_records.json"),
        meta / "country_export_records.json",
    )
    (meta / "local_validation.json").write_text(
        json.dumps(proof, ensure_ascii=False, indent=2) + "\n"
    )
    # Preserve earlier figure entries while updating the new road-map pointers.
    existing = args.folder / "MANIFEST.json"
    shutil.copy2(existing, meta / "MANIFEST.before_fig2e.json")
    m = json.loads(existing.read_text())
    m["fig2_e.csv"][
        "use"
    ] = "Fig. 2e percolation inset only; road-level map is fig2_e.gpkg"
    m["fig2_e.gpkg"] = {
        "source": str(meta / "bulk_delivery_manifest.json"),
        "layer": "unpaved_delta_v",
        "rows": manifest["roads"],
        "countries": 49,
        "crs": "EPSG:4326",
        "geometry": "original FRST road lines, every baseline unpaved speed row >=50m",
        "plot_field": "speed_loss_pct (alias delta_V_pct), positive=slowdown",
        "formula": "100*(V_normal-V_extreme)/V_normal",
        "network_subset": "in_country_network=True selects the >=100m national-network cohort",
        "bytes": manifest["gpkg_bytes"],
        "sha256": manifest["gpkg_sha256"],
        "validation_report": "fig2_e.validation.json",
        "status": "PASS",
    }
    m["fig2_e_roads_country_summary.csv"] = {
        "rows": 49,
        "source": "same verified Fig. 2e road map",
        "sha256": sha(args.folder / "fig2_e_roads_country_summary.csv"),
    }
    existing.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n")
    readme = args.folder / "README.md"
    shutil.copy2(readme, meta / "README.before_fig2e.md")
    lines = readme.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.startswith("| 2e |"):
            lines[i] = (
                f'| 2e | `fig2_e.gpkg` + `fig2_e_roads_country_summary.csv`；`fig2_e.csv` 为插图 | GPKG 为 49 国 {manifest["roads"]:,} 条新版未铺装道路原始折线，图层 `unpaved_delta_v`，以 `speed_loss_pct`（同 `delta_V_pct`）着色，正值表示降速。CSV `fig2_e.csv` 仍仅供渗流插图；旧 93.4% 不复用。 |'
            )
        elif "Fig. 2e 的主地图数据缺失" in line:
            lines[i] = line.replace(
                "Fig. 2e 的主地图数据缺失", "Fig. 2e 的完整新版道路速度地图已重建并校验"
            )
        if "不要把 Fig. 2e 的插图 CSV 当作主地图数据。" in lines[i]:
            lines[i] = lines[i].replace(
                "不要把 Fig. 2e 的插图 CSV 当作主地图数据。",
                "Fig. 2e 主地图使用 GPKG；渗流插图使用独立 CSV。",
            )
    lines += [
        "",
        "## Fig. 2e 道路地图（2026-11-02）",
        "",
        "全量地图沿用原道路速度程序的长度阈值 ≥50 m。网络计算采用 ≥100 m，因此地图另含 `in_country_network` 标识；`in_country_lcc` 在网络外道路上为空。速度单位为 km/h，已包含一次通行率作用。",
        "",
        "`speed_loss_pct = delta_V_pct = 100*(V_normal-V_extreme)/V_normal`，正值为降速、负值为模型增速；`speed_change_pct` 与其互为负号，保留所有正负值。原网络检查点中的 `delta_V_pct` 使用有符号速度变化定义，与本绘图层的损失定义符号相反；数据来源与符号转换已逐道路校验。",
        "",
        "这是道路速度损失率地图，不能称为道路可达性损失率。所有源道路 ID、几何与基准速度均经过来源 SHA 和读回校验；源 LineString 仅包装为单部分 MultiLineString，坐标不简化。",
        "",
        "完整地图保留南非离岸岛屿等源数据范围。复现原大陆主图布局时可按原绘图范围 `[xmin=-19.24, ymin=-36.63, xmax=52.70, ymax=39.14]` 裁切显示；不要据此删除完整地图中的离岸道路。",
        "",
        '文件包含数百万道路，按国家或 bbox 分批读取。示例：`gpd.read_file("fig2_e.gpkg", layer="unpaved_delta_v", where="country=\'Kenya\'", engine="pyogrio")`；已有国家索引与 RTree 空间索引。国家汇总表分别提供全速度样本和网络样本的条数及均值，避免混用两个长度口径。',
        "",
    ]
    readme.write_text("\n".join(lines))
    if args.cleanup_staging:
        for item in manifest["parts"]:
            (args.staging / item["file"]).unlink()
        if local.exists():
            local.unlink()
    print(
        json.dumps(
            {
                "status": "PASS",
                "file": str(gpkg),
                "roads": manifest["roads"],
                "countries": 49,
                "bytes": manifest["gpkg_bytes"],
                "sha256": manifest["gpkg_sha256"],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--staging", type=Path, required=True)
    p.add_argument("--folder", type=Path, required=True)
    p.add_argument(
        "--cleanup-staging",
        action="store_true",
        help="Remove verified staging parts after local archive validation",
    )
    run(p.parse_args())
