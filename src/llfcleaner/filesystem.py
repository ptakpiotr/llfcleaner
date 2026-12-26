"""Linux filesystem operations that reject symlinks in every path component."""

import os
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class SafetyError(ValueError):
    pass


PROTECTED = tuple(
    Path(path)
    for path in (
        "/bin",
        "/boot",
        "/dev",
        "/etc",
        "/lib",
        "/lib64",
        "/proc",
        "/run",
        "/sbin",
        "/sys",
        "/usr",
        "/var/lib",
    )
)


def normalize(path: str | Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(path)))


def is_within(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def is_protected(path: Path) -> bool:
    return any(is_within(path, parent) for parent in PROTECTED)


@contextmanager
def open_directory(path: Path) -> Iterator[int]:
    """Open an absolute directory without following any symlink components."""
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for component in path.parts[1:]:
            next_fd = os.open(
                component,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=fd,
            )
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


def read_regular(path: Path) -> str:
    with open_directory(path.parent) as parent_fd:
        fd = os.open(
            path.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=parent_fd,
        )
        with os.fdopen(fd, "r", encoding="utf-8") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise SafetyError(f"Not a regular file: {path}")
            return source.read()
