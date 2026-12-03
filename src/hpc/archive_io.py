"""Checksum and cloud acknowledgement helpers for bulk result collection."""

import hashlib
from pathlib import PurePosixPath
import subprocess


def stream_sha(stream):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def safe_member(name):
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError(f"Unsafe archive member: {name}")
    return path


def upload_acknowledged(command, paths):
    """An absent provider-specific verifier never implies a completed upload."""
    if command is None:
        return False
    return (
        subprocess.run(
            [str(command), *map(str, paths)],
            capture_output=True,
            text=True,
            timeout=120,
        ).returncode
        == 0
    )
