import os
import stat
from pathlib import Path
from typing import Sequence

from llfcleaner.config import load_exclusions
from llfcleaner.filesystem import (
    SafetyError,
    is_within,
    normalize,
    open_directory,
)
from llfcleaner.models import CleanResult, FileRecord


def clean(
    directory: str | Path,
    files: Sequence[FileRecord],
    *,
    dry_run: bool = False,
    confirmed: bool = False,
) -> CleanResult:
    """Revalidate approved snapshots and unlink only those regular files."""
    if not dry_run and not confirmed:
        raise SafetyError("Deletion requires explicit confirmation")
    root = normalize(directory)
    load_exclusions(root)
    result = CleanResult(dry_run)
    seen: set[Path] = set()
    for file in files:
        try:
            path = file.path
            if (
                path != normalize(path)
                or not is_within(path, root)
                or path == root
            ):
                raise SafetyError(
                    f"File is outside the scan directory: {path}"
                )
            if path in seen:
                raise SafetyError(f"Duplicate candidate: {path}")
            seen.add(path)
            rules = load_exclusions(root)
            if rules.excludes(path):
                raise SafetyError(f"File is excluded or protected: {path}")
            with open_directory(path.parent) as fd:
                # Check that the opened parent is still reachable at this path.
                with open_directory(path.parent) as check_fd:
                    parent = os.fstat(fd)
                    check = os.fstat(check_fd)
                    if (parent.st_dev, parent.st_ino) != (
                        check.st_dev,
                        check.st_ino,
                    ):
                        raise SafetyError(
                            f"Parent directory changed: {path.parent}"
                        )
                info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or FileRecord.from_stat(path, info) != file
                ):
                    raise SafetyError(f"File changed since approval: {path}")
                result.candidates.append(file)
                if not dry_run:
                    os.unlink(path.name, dir_fd=fd)
                    result.deleted.append(file)
        except (OSError, ValueError) as exc:
            result.errors.append(str(exc))
    return result
