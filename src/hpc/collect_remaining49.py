"""Finite collector: poll this submitted batch, verify bulk results, then finalize."""

from recalc.validation import require
from pathlib import Path
from hpc.archive_io import upload_acknowledged
from recalc.paths import require_path
import argparse, datetime as dt, hashlib, json, os, subprocess, sys, tarfile, time


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def write(p, x):
    q = p.with_name(p.name + ".tmp")
    q.write_text(json.dumps(x, indent=2, ensure_ascii=False) + "\n")
    q.replace(p)


def stream_sha(f):
    h = hashlib.sha256()
    for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
        h.update(b)
    return h.hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--control", required=True)
    p.add_argument("--cloud", type=Path, required=True)
    p.add_argument("--finalizer", type=Path)
    p.add_argument("--max-hours", type=float, default=48)
    p.add_argument("--sync-check", type=Path)
    p.add_argument("--host", required=True)
    p.add_argument("--user", required=True)
    p.add_argument("--root", default="<HPC_ROOT>/remaining49-20261030")
    p.add_argument("--folder", required=True)
    p.add_argument("--meta-name", default="remaining49_20261030")
    p.add_argument("--archive-dir", default="20261030_scope49_remaining")
    p.add_argument("--expected-trials", type=int, default=406)
    p.add_argument("--expected-future", type=int, default=14)
    p.add_argument("--relay-index", type=Path)
    a = p.parse_args()
    require_path(a.cloud)
    require_path(Path(a.root))
    root = a.root
    folder = a.folder
    meta = a.cloud / "05_manifests" / a.meta_name
    require_path(meta).mkdir(parents=True, exist_ok=True)
    dest = (
        a.cloud
        / "02_derived_checkpoints/reviewer_recalculation"
        / a.archive_dir
        / "archives"
    )
    require_path(dest).mkdir(parents=True, exist_ok=True)
    tables = a.cloud / "06_统计检验与结果数据/recalc_20261030_scope49_complete"
    require_path(tables).mkdir(parents=True, exist_ok=True)
    statefile = meta / "collection_state.json"
    state = {
        "started_at": now(),
        "pid": os.getpid(),
        "status": "WAITING_FOR_REMOTE_BATCH",
        "archive_verified": False,
        "icloud_upload_confirmed": False,
    }
    if statefile.exists():
        state.update(json.loads(statefile.read_text()), pid=os.getpid())
    start = time.monotonic()
    rclone = "rclone"
    scratch = Path("/tmp/pavement-remaining49-20261030/collection")
    require_path(scratch).mkdir(parents=True, exist_ok=True)
    while time.monotonic() - start < a.max_hours * 3600:
        try:
            code = (
                "from pathlib import Path\nimport json,subprocess\nr=Path("
                + repr(root)
                + ")\ns={p.stem:json.loads(p.read_text()) for p in (r/'status').glob('*.json')}\narchives={p.name:json.loads(p.read_text()) for p in (r/'archives').glob('*.json')}\nq=subprocess.run(['qstat','-u',"
                + repr(a.user)
                + "],stdout=subprocess.PIPE,universal_newlines=True,timeout=20)\nprint(json.dumps({'checked_at':__import__('datetime').datetime.utcnow().isoformat()+'Z','products':s,'archives':archives,'queue':q.stdout,'submitted_jobs':json.loads((r/'submitted_jobs.json').read_text())}))"
            )
            if state.get("archive_verified"):
                # All remote bytes and members are already verified locally.
                # Finishing native iCloud upload must not depend on a live SSH session.
                snapshot = json.loads((meta / "live_remote_snapshot.json").read_text())
            else:
                r = subprocess.run(
                    [
                        "ssh",
                        "-S",
                        a.control,
                        "-o",
                        "BatchMode=yes",
                        "-o",
                        "ConnectTimeout=10",
                        a.host,
                        "python3 -",
                    ],
                    input=code,
                    capture_output=True,
                    text=True,
                    timeout=45,
                    check=True,
                )
                snapshot = json.loads(r.stdout)
                write(meta / "live_remote_snapshot.json", snapshot)
            state.update(last_checked_at=now(), last_error=None)
            failed = {
                k: v
                for k, v in snapshot["products"].items()
                if v.get("status") == "FAILED"
            }
            if failed:
                state.update(
                    status="COMPUTATION_FAILURE_REQUIRES_REVIEW", failed_stages=failed
                )
                write(statefile, state)
                print(now(), "COMPUTATION_FAILURE", list(failed), flush=True)
                return 2
            summary = snapshot["products"].get("summary", {})
            if summary.get("status") != "PASS":
                state["status"] = "WAITING_FOR_REMOTE_BATCH"
                write(statefile, state)
                time.sleep(45)
                continue
            manifest = snapshot["archives"].get("remaining49_results.manifest.json")
            inventory = snapshot["archives"].get("remaining49_results.inventory.json")
            require(
                (
                    manifest
                    and inventory
                    and manifest["status"] == "PASS"
                    and manifest["country_count"] == 49
                ),
                ("Validation failed in collect_remaining49.py:42"),
            )
            name = manifest["archive"]
            archive = dest / name
            write(dest / "remaining49_results.manifest.json", manifest)
            write(dest / "remaining49_results.inventory.json", inventory)
            if not state.get("archive_verified"):
                if not archive.exists():
                    if a.relay_index and a.relay_index.exists():
                        items = json.loads(a.relay_index.read_text())
                    else:
                        ls = subprocess.run(
                            [
                                rclone,
                                "lsjson",
                                "gdrive:",
                                "--drive-root-folder-id",
                                folder,
                                "--files-only",
                                "--retries",
                                "1",
                                "--low-level-retries",
                                "2",
                                "--timeout",
                                "30s",
                            ],
                            capture_output=True,
                            text=True,
                            timeout=90,
                            check=True,
                        )
                        items = json.loads(ls.stdout)
                    item = next(
                        (
                            v
                            for v in items
                            if v["Name"] == name and int(v["Size"]) == manifest["bytes"]
                        ),
                        None,
                    )
                    if not item:
                        state["status"] = "WAITING_FOR_BULK_RELAY"
                        write(statefile, state)
                        time.sleep(45)
                        continue
                    state["status"] = "BULK_DOWNLOAD"
                    write(statefile, state)
                    subprocess.run(
                        [
                            rclone,
                            "backend",
                            "copyid",
                            "gdrive:",
                            item["ID"],
                            str(scratch / name),
                            "--retries",
                            "4",
                            "--retries-sleep",
                            "30s",
                            "--low-level-retries",
                            "8",
                            "--stats",
                            "60s",
                            "--log-level",
                            "INFO",
                        ],
                        check=True,
                        timeout=14400,
                    )
                    (scratch / name).replace(archive)
                with archive.open("rb") as f:
                    require(
                        (stream_sha(f) == manifest["sha256"]),
                        ("Validation failed in collect_remaining49.py:57"),
                    )
                require(
                    (archive.stat().st_size == manifest["bytes"]),
                    ("Validation failed in collect_remaining49.py:58"),
                )
                proc = subprocess.Popen(
                    ["zstd", "-dc", str(archive)], stdout=subprocess.PIPE
                )
                seen = set()
                with tarfile.open(fileobj=proc.stdout, mode="r|") as t:
                    for member in t:
                        if not member.isfile():
                            continue
                        src = t.extractfile(member)
                        if member.name == "archive_inventory.json":
                            require(
                                (stream_sha(src) == manifest["inventory_sha256"]),
                                ("Validation failed in collect_remaining49.py:65"),
                            )
                            continue
                        require(
                            (
                                member.name in inventory["member_sha256"]
                                and member.name not in seen
                            ),
                            ("Validation failed in collect_remaining49.py:66"),
                        )
                        if member.name.startswith("results/summary/"):
                            data = src.read()
                            require(
                                (
                                    hashlib.sha256(data).hexdigest()
                                    == inventory["member_sha256"][member.name]
                                ),
                                ("Validation failed in collect_remaining49.py:68"),
                            )
                            (tables / Path(member.name).name).write_bytes(data)
                        else:
                            require(
                                (
                                    stream_sha(src)
                                    == inventory["member_sha256"][member.name]
                                ),
                                (member.name),
                            )
                        seen.add(member.name)
                proc.stdout.close()
                require(
                    (proc.wait() == 0 and seen == set(inventory["member_sha256"])),
                    ("Validation failed in collect_remaining49.py:72"),
                )
                register = json.loads((tables / "result_register49.json").read_text())
                require(
                    (
                        register["country_count"] == 49
                        and register["intervention_trials"] == a.expected_trials
                        and register["health_country_trial_rows"]
                        == 49 * a.expected_trials
                        and register["future_comparisons"] == a.expected_future
                    ),
                    ("Validation failed in collect_remaining49.py:73"),
                )
                state.update(
                    status="LOCAL_ARCHIVE_AND_ALL_MEMBERS_VERIFIED",
                    archive_verified=True,
                    archive_sha256=manifest["sha256"],
                    verified_members=len(seen),
                    archive_bytes=manifest["bytes"],
                    verified_at=now(),
                )
                write(statefile, state)
                print(now(), "ALL_RESULTS_LOCAL_VERIFIED", len(seen), flush=True)
            files = [archive] + list(tables.glob("*.csv"))
            acknowledged = upload_acknowledged(a.sync_check, files)
            if a.sync_check is None:
                state.update(
                    status="LOCAL_VERIFIED_UPLOAD_UNCHECKED",
                    icloud_upload_confirmed=False,
                )
                write(statefile, state)
                return 0
            if not acknowledged:
                state["status"] = "LOCAL_VERIFIED_WAITING_FOR_ICLOUD"
                write(statefile, state)
                time.sleep(30)
                continue
            state.update(icloud_upload_confirmed=True, icloud_confirmed_at=now())
            write(meta / "remote_completion_verified.json", state)
            if a.finalizer:
                subprocess.run(
                    [sys.executable, str(a.finalizer)], check=True, timeout=900
                )
            state.update(
                status="ALL_RESULTS_VERIFIED_CLOUD_ACKNOWLEDGED", finished_at=now()
            )
            write(statefile, state)
            print(now(), state["status"], flush=True)
            return 0
        except Exception as e:
            state.update(
                status="RETRY_PENDING", last_error=str(e), last_checked_at=now()
            )
            write(statefile, state)
            print(now(), "RETRY", type(e).__name__, str(e), flush=True)
            time.sleep(45)
    state.update(status="COLLECTION_TIME_LIMIT_REQUIRES_RESUME", stopped_at=now())
    write(statefile, state)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
