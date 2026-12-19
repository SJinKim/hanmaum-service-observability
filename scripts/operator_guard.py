"""Local preconditions for the Azure Grafana operator commands."""

import stat
from contextlib import contextmanager
from pathlib import Path


def check_reader(directory):
    check_grafana_file(directory / "loki-datasource.json")


def check_grafana_file(path):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != 472
        or stat.S_IMODE(info.st_mode) != 0o400
        or not info.st_size
    ):
        raise RuntimeError("Require a nonempty Grafana-owned 0400 secret file")


@contextmanager
def transport_key(path=Path("/run/hanmaum-monitoring/grafana-transport.key")):
    """Consume a fresh operator-provided key on tmpfs, even on decryption failure."""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise RuntimeError("Require a private root-owned one-time transport key")
    try:
        yield str(path)
    finally:
        path.unlink()
