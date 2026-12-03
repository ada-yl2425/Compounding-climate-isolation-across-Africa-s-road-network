"""Download explicitly registered files and verify them before atomic placement."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

from hpc.verify_manifest import ManifestError, _safe_staged_file, file_sha256
from recalc.paths import require_path


def validate_entries(manifest, root):
    if manifest.get("schema_version") != 1 or not manifest.get("files"):
        raise ManifestError("A version-1 manifest with concrete files is required")
    root = require_path(root).resolve()
    seen = set()
    for entry in manifest["files"]:
        name = entry["path"]
        path = Path(name)
        if path.is_absolute() or not path.parts or ".." in path.parts or name in seen:
            raise ManifestError(f"Unsafe or duplicate download path: {name}")
        seen.add(name)
        if not (root / path).resolve().is_relative_to(root):
            raise ManifestError(f"Download path escapes the destination: {name}")
        if urlparse(entry["url"]).scheme != "https" or "<" in entry["url"]:
            raise ManifestError(f"A concrete HTTPS URL is required for {name}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(entry["sha256"])):
            raise ManifestError(f"A recorded SHA-256 is required for {name}")
        size = entry["bytes"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ManifestError(f"Invalid byte count for {name}")
    return root


def download(manifest, root):
    root = validate_entries(manifest, root)
    require_path(root).mkdir(parents=True, exist_ok=True)
    for entry in manifest["files"]:
        target = root / entry["path"]
        if target.exists():
            existing = _safe_staged_file(root, entry["path"])
            if (
                existing.stat().st_size != entry["bytes"]
                or file_sha256(existing) != entry["sha256"]
            ):
                raise ManifestError(
                    f"Existing input differs from the registry: {entry['path']}"
                )
            continue
        require_path(target.parent).mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        if partial.is_symlink():
            raise ManifestError(f"Download temporary path is a symlink: {partial}")
        digest = hashlib.sha256()
        count = 0
        with (
            urlopen(entry["url"], timeout=120) as response,
            partial.open("wb") as output,
        ):
            for block in iter(lambda: response.read(8 * 1024 * 1024), b""):
                count += len(block)
                if count > entry["bytes"]:
                    raise ManifestError(
                        f"Download exceeds the registered size: {entry['path']}"
                    )
                digest.update(block)
                output.write(block)
        if count != entry["bytes"] or digest.hexdigest() != entry["sha256"]:
            raise ManifestError(f"Download size or SHA-256 mismatch: {entry['path']}")
        partial.replace(target)
    return {"status": "PASS", "files": len(manifest["files"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    if args.check_only:
        validate_entries(manifest, args.root)
        print(json.dumps({"status": "VALID_MANIFEST", "files": len(manifest["files"])}))
    else:
        print(json.dumps(download(manifest, args.root)))


if __name__ == "__main__":
    main()
