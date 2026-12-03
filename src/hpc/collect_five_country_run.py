"""One finite transfer process for the submitted five-country run.

Polls the submitted run, downloads completed bulk archives, verifies every
member, and places summaries and receipts in iCloud. It never deletes remote
sources. Restart with the same arguments to resume verified checkpoints.
"""

from recalc.validation import require

from recalc.paths import ARCHIVE_ROOT, require_path
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import shlex
import os
import signal
import subprocess
import tarfile
import time


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def write(path, value):
    require_path(path.parent).mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


def sha_stream(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def sha(path):
    with path.open("rb") as stream:
        return sha_stream(stream)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ssh-control", required=True)
    p.add_argument("--host", default="cx3")
    p.add_argument("--root", default="<HPC_ROOT>/five-repair-20261030")
    p.add_argument("--cloud", type=Path, default=ARCHIVE_ROOT)
    p.add_argument("--interval", type=int, default=60)
    p.add_argument("--max-hours", type=float, default=48)
    p.add_argument(
        "--drive-relay",
        help="Existing private rclone relay for bulk archives, avoiding stalled SSH streams",
    )
    a = p.parse_args()
    require_path(a.cloud)
    require_path(Path(a.root))
    manifests = a.cloud / "05_manifests/five_repair_20261030"
    summaries = a.cloud / "06_统计检验与结果数据/recalc_20261030_five_repaired"
    archives = {
        "speed": a.cloud
        / "02_derived_checkpoints/road_speed/terrain_speed_five_repaired_20261030/archives",
        "analysis": a.cloud
        / "02_derived_checkpoints/reviewer_recalculation/20261030_five_repaired/archives",
    }
    for directory in [manifests, summaries, *archives.values()]:
        require_path(directory).mkdir(parents=True, exist_ok=True)
    ssh = [
        "ssh",
        "-S",
        a.ssh_control,
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
        a.host,
    ]
    scp = [
        "scp",
        "-o",
        "ControlPath=" + a.ssh_control,
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
    ]

    def fetch(remote, destination, timeout=14400):
        require_path(destination.parent).mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".partial")
        if (
            a.drive_relay
            and destination.name.endswith(".tar.gz")
            and "/archives/" in remote
        ):
            command = [
                "rclone",
                "copyto",
                a.drive_relay.rstrip("/") + "/" + Path(remote).name,
                str(partial),
                "--transfers",
                "1",
                "--checkers",
                "1",
                "--tpslimit",
                "1",
                "--retries",
                "2",
                "--low-level-retries",
                "3",
                "--contimeout",
                "15s",
                "--timeout",
                "120s",
                "--stats",
                "30s",
                "--stats-one-line",
            ]
        elif destination.name.endswith(".tar.gz") and "/archives/" in remote:
            command = [
                "/usr/bin/rsync",
                "--partial",
                "--append",
                "--timeout=120",
                "--stats",
                "-e",
                " ".join(shlex.quote(v) for v in ssh[:-1]),
                a.host + ":" + remote,
                str(partial),
            ]
        else:
            command = scp + [a.host + ":" + remote, str(partial)]
        child = subprocess.Popen(command, start_new_session=True)
        try:
            result = child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGTERM)
            child.wait(timeout=10)
            raise
        if result:
            raise subprocess.CalledProcessError(result, child.args)
        partial.replace(destination)

    state = {
        "started_at": now(),
        "status": "WAITING_FOR_JOBS",
        "pid": __import__("os").getpid(),
        "run_root": a.root,
        "icloud_note": "Files verified in local iCloud folder; cloud upload acknowledgement is a separate state.",
        "categories": {},
    }
    state_path = manifests / "transfer_state.json"
    if state_path.exists():
        state["categories"] = json.loads(state_path.read_text()).get("categories", {})
    write(state_path, state)
    started = time.monotonic()
    while time.monotonic() - started < a.max_hours * 3600:
        try:
            # Small provenance copies retry with the same checkpoints as results.
            for name in [
                "code_snapshot.tar.gz",
                "code_snapshot.json",
                "submitted_jobs.json",
                "deployment.tar.gz",
            ]:
                if not (manifests / name).exists():
                    fetch(a.root + "/" + name, manifests / name, timeout=120)
            command = (
                "python3 "
                + shlex.quote(a.root + "/code/src/hpc/five_country_status.py")
                + " --root "
                + shlex.quote(a.root)
            )
            result = subprocess.run(
                ssh + [command],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                check=True,
                timeout=90,
            )
            current = json.loads(result.stdout)
            write(manifests / "job_status_snapshot.json", current)
            state.update(
                last_checked_at=now(), status="WAITING_FOR_JOBS", last_error=None
            )
            for category in ["speed", "analysis"]:
                if (
                    state["categories"].get(category, {}).get("status")
                    == "LOCAL_ICLOUD_VERIFIED"
                ):
                    continue
                product = current["jobs"].get("pack_" + category, {}).get("product")
                if not product or product["status"] != "PASS":
                    continue
                meta = current["archives"][category + "5.manifest"]
                folder = archives[category]
                for suffix in ["manifest.json", "inventory.json"]:
                    fetch(
                        a.root + "/archives/" + category + "5." + suffix,
                        folder / (category + "5." + suffix),
                    )
                inventory_path = folder / (category + "5.inventory.json")
                require(
                    (sha(inventory_path) == meta["inventory_sha256"]),
                    ("Validation failed in collect_five_country_run.py:118"),
                )
                archive = folder / meta["archive"]
                if (
                    not archive.exists()
                    or archive.stat().st_size != meta["bytes"]
                    or sha(archive) != meta["sha256"]
                ):
                    state.update(status="DOWNLOADING_" + category.upper())
                    write(state_path, state)
                    fetch(a.root + "/archives/" + meta["archive"], archive)
                require(
                    (
                        archive.stat().st_size == meta["bytes"]
                        and sha(archive) == meta["sha256"]
                    ),
                    ("Validation failed in collect_five_country_run.py:124"),
                )
                expected = json.loads(inventory_path.read_text())["member_sha256"]
                seen = set()
                with tarfile.open(archive, "r|gz") as stream:
                    for member in stream:
                        if not member.isfile():
                            continue
                        source = stream.extractfile(member)
                        if member.name == "archive_inventory.json":
                            require(
                                (sha_stream(source) == meta["inventory_sha256"]),
                                (
                                    "Validation failed in collect_five_country_run.py:133"
                                ),
                            )
                        else:
                            require(
                                (member.name in expected and member.name not in seen),
                                (
                                    "Validation failed in collect_five_country_run.py:135"
                                ),
                            )
                            # Only small summary CSV/JSON files are expanded locally.
                            if member.name.startswith("summaries/" + category + "/"):
                                data = source.read()
                                require(
                                    (
                                        hashlib.sha256(data).hexdigest()
                                        == expected[member.name]
                                    ),
                                    (
                                        "Validation failed in collect_five_country_run.py:139"
                                    ),
                                )
                                target = summaries / Path(member.name).name
                                target.write_bytes(data)
                            else:
                                require(
                                    (sha_stream(source) == expected[member.name]),
                                    (member.name),
                                )
                            seen.add(member.name)
                require(
                    (seen == set(expected)),
                    ("Validation failed in collect_five_country_run.py:145"),
                )
                receipt = {
                    "status": "LOCAL_ICLOUD_VERIFIED",
                    "verified_at": now(),
                    "archive": str(archive),
                    "archive_sha256": meta["sha256"],
                    "member_count_verified": len(seen),
                    "cloud_upload_acknowledged": False,
                    "remote_sources_retained": True,
                }
                state["categories"][category] = receipt
                write(manifests / (category + "_icloud_receipt.json"), receipt)
                write(state_path, state)
                print(now(), category, "LOCAL_ICLOUD_VERIFIED", flush=True)
            if len(state["categories"]) == 2 and all(
                v.get("status") == "LOCAL_ICLOUD_VERIFIED"
                for v in state["categories"].values()
            ):
                state.update(
                    status="ALL_RESULTS_LOCAL_ICLOUD_VERIFIED", finished_at=now()
                )
                write(state_path, state)
                return
            failed = [
                k
                for k, v in current["jobs"].items()
                if (v.get("product") or {}).get("status") == "FAILED"
                or (v.get("pbs_state") == "F" and v.get("exit_status") not in (None, 0))
            ]
            if failed:
                state.update(status="JOB_FAILURE_REQUIRES_REVIEW", failed_jobs=failed)
            write(state_path, state)
        except Exception as exc:
            state.update(
                status="TRANSFER_RETRY_PENDING",
                last_checked_at=now(),
                last_error=str(exc),
            )
            write(state_path, state)
            print(now(), "RETRY", str(exc), flush=True)
        time.sleep(a.interval)
    state.update(status="TIME_LIMIT_REQUIRES_RESUME", stopped_at=now())
    write(state_path, state)


if __name__ == "__main__":
    main()
