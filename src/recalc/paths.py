"""Portable roots for local data, cluster inputs and verified archives."""

import os
from pathlib import Path


def configured_path(variable: str, placeholder: str) -> Path:
    return Path(os.environ.get(variable, placeholder)).expanduser()


DATA_ROOT = configured_path("AFRICA_PAVEMENT_BASE", "<DATA_ROOT>")
HPC_ROOT = configured_path("AFRICA_HPC_ROOT", "<HPC_ROOT>")
ARCHIVE_ROOT = configured_path("AFRICA_ARCHIVE_ROOT", "<ARCHIVE_ROOT>")


def require_path(path: Path) -> Path:
    """Reject an unconfigured template before creating outputs or reading inputs."""
    if "<" in str(path) or ">" in str(path):
        raise ValueError(f"Configure a data root or pass an explicit path: {path}")
    return path
