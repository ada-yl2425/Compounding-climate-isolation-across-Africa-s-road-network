"""Collect a finite result batch, verify every member and retain its receipt."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import time

from hpc.archive_io import safe_member, stream_sha, upload_acknowledged
from hpc.verify_manifest import file_sha256
from recalc.paths import ARCHIVE_ROOT, require_path


def now():
    return datetime.now(timezone.utc).isoformat()


def collect(archive, manifest_path, inventory_path, destination, tables):
    manifest = json.loads(manifest_path.read_text())
    inventory = json.loads(inventory_path.read_text())
    if (
        manifest["status"] != "PASS"
        or archive.stat().st_size != manifest["bytes"]
        or file_sha256(archive) != manifest["sha256"]
    ):
        raise ValueError("Archive does not match its release manifest")
    expected = {item["path"]: item for item in inventory}
    if len(expected) != len(inventory) or len(expected) != manifest["member_count"]:
        raise ValueError("Inventory contains duplicate or missing members")
    for name in expected:
        safe_member(name)
    require_path(tables).mkdir(parents=True, exist_ok=True)
    require_path(destination).mkdir(parents=True, exist_ok=True)
    outputs = []
    with tarfile.open(archive, "r:gz") as stream:
        members = stream.getmembers()
        if len(members) != len(expected) or len({m.name for m in members}) != len(
            members
        ):
            raise ValueError("Archive member count or uniqueness mismatch")
        for member in members:
            if not member.isfile() or member.name not in expected:
                raise ValueError(f"Unregistered archive member: {member.name}")
            record = expected[member.name]
            if (
                member.size != record["bytes"]
                or stream_sha(stream.extractfile(member)) != record["sha256"]
            ):
                raise ValueError(f"Member checksum mismatch: {member.name}")
        for member in members:
            if member.name.startswith("results/summary/") and member.name.endswith(
                ".csv"
            ):
                target = tables / Path(member.name).name
                with stream.extractfile(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                outputs.append(target)
    for source in [archive, manifest_path, inventory_path]:
        target = destination / source.name
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
        outputs.append(target)
    return outputs, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=["random", "result3"], default="random")
    parser.add_argument("--local-archive", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--cloud", type=Path, default=ARCHIVE_ROOT)
    parser.add_argument(
        "--drive-relay", help="Configured rclone remote and folder for this batch"
    )
    parser.add_argument(
        "--sync-check",
        type=Path,
        help="Provider-specific upload verifier; zero exit means acknowledged",
    )
    parser.add_argument("--max-hours", type=float, default=24)
    args = parser.parse_args()
    cloud = require_path(args.cloud)
    if not args.local_archive and not args.drive_relay:
        parser.error("Supply --local-archive or --drive-relay")
    prefix = (
        "random_precision49_20261101"
        if args.kind == "random"
        else "result3_robustness49_20261101"
    )
    meta = cloud / "05_manifests" / prefix
    require_path(meta).mkdir(parents=True, exist_ok=True)
    staging = meta / "staging"
    require_path(staging).mkdir(exist_ok=True)
    destination = (
        cloud
        / "02_derived_checkpoints/reviewer_recalculation/20261031_scope49_worldpop/archives"
    )
    name = (
        "recalc_20261030_scope49_random1500"
        if args.kind == "random"
        else "recalc_20261101_result3_robustness49"
    )
    tables = cloud / "06_统计检验与结果数据" / name
    state = {
        "status": "WAITING_FOR_ARCHIVE",
        "started_at": now(),
        "cloud_upload_acknowledged": False,
    }
    state_path = meta / "collection_state.json"
    deadline = time.monotonic() + args.max_hours * 3600
    outputs = None
    while time.monotonic() < deadline:
        try:
            if outputs is None:
                if args.local_archive:
                    archive = args.local_archive
                    manifest_path = args.manifest or archive.with_name(
                        prefix + ".manifest.json"
                    )
                    inventory_path = args.inventory or archive.with_name(
                        prefix + ".inventory.json"
                    )
                else:
                    for suffix in [".manifest.json", ".inventory.json", ".tar.gz"]:
                        subprocess.run(
                            [
                                "rclone",
                                "copyto",
                                args.drive_relay.rstrip("/") + "/" + prefix + suffix,
                                str(staging / (prefix + suffix)),
                            ],
                            check=True,
                            timeout=1800,
                        )
                    archive = staging / (prefix + ".tar.gz")
                    manifest_path = staging / (prefix + ".manifest.json")
                    inventory_path = staging / (prefix + ".inventory.json")
                outputs, manifest = collect(
                    archive, manifest_path, inventory_path, destination, tables
                )
                state.update(
                    status="LOCAL_VERIFIED_UPLOAD_UNCHECKED",
                    archive_sha256=manifest["sha256"],
                    outputs={
                        str(p.relative_to(cloud)): file_sha256(p) for p in outputs
                    },
                )
            if upload_acknowledged(args.sync_check, outputs):
                state.update(
                    status="COMPLETE", cloud_upload_acknowledged=True, finished_at=now()
                )
            state_path.write_text(json.dumps(state, indent=2) + "\n")
            if args.sync_check is None or state["cloud_upload_acknowledged"]:
                return 0
        except Exception as exc:
            state.update(
                status="RETRY_PENDING", last_error=str(exc), last_checked_at=now()
            )
            state_path.write_text(json.dumps(state, indent=2) + "\n")
            if args.local_archive:
                raise
        time.sleep(30)
    state.update(status="TIME_LIMIT_REACHED", stopped_at=now())
    state_path.write_text(json.dumps(state, indent=2) + "\n")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
