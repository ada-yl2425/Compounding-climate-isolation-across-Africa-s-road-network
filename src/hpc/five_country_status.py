"""Small read-only PBS/product status snapshot; compatible with login Python 3.6."""

import argparse
import datetime
import json
from pathlib import Path
import subprocess


def snapshot(root):
    jobs = json.loads((root / "submitted_jobs.json").read_text())
    command = ["qstat", "-x", "-f", "-F", "json"]
    command.extend(job["job_id"] for job in jobs.values())
    result = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True
    )
    try:
        scheduler = json.loads(result.stdout).get("Jobs", {})
    except ValueError:
        scheduler = {}
    entries = {}
    for key, job in jobs.items():
        actual = scheduler.get(job["job_id"], {})
        status_file = root / "status" / (key + ".json")
        product = json.loads(status_file.read_text()) if status_file.exists() else None
        entries[key] = {
            "job_id": job["job_id"],
            "dependencies": job["dependencies"],
            "pbs_state": actual.get("job_state"),
            "exit_status": actual.get("Exit_status"),
            "walltime": actual.get("resources_used", {}).get("walltime"),
            "comment": actual.get("comment"),
            "product": product,
            "log": str(root / "logs" / (key + ".log")),
        }
    archives = {
        p.stem: json.loads(p.read_text())
        for p in (root / "archives").glob("*.manifest.json")
    }
    return {
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "run_root": str(root),
        "jobs": entries,
        "archives": archives,
        "scheduler_error": result.stderr.strip() if result.returncode else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(snapshot(args.root), indent=2))
