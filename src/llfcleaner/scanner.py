import heapq
import os
import re
import shutil
import stat
from decimal import Decimal, InvalidOperation
from pathlib import Path
from threading import Event

from llfcleaner.config import load_exclusions
from llfcleaner.filesystem import SafetyError, normalize, open_directory
from llfcleaner.models import DiskUsage, FileRecord, ScanResult


def parse_size(value: str) -> int:
    """Parse decimal units (1 KB = 1000 bytes); bare numbers mean bytes."""
    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|TB)?\s*", value, re.I
    )
    if not match:
        raise ValueError(
            "Size must be a non-negative number with B, KB, MB, GB or TB"
        )
    try:
        size = Decimal(match[1]) * (
            1000
            ** ("B", "KB", "MB", "GB", "TB").index((match[2] or "B").upper())
        )
        if size != size.to_integral_value():
            raise ValueError("Size must resolve to a whole number of bytes")
        return int(size)
    except InvalidOperation as exc:
        raise ValueError("Invalid size") from exc


def scan(
    directory: str | Path,
    min_size: int = 100_000_000,
    limit: int | None = None,
    *,
    cancel: Event | None = None,
) -> ScanResult:
    """Find regular files of at least min_size bytes, largest first."""
    if min_size < 0 or (limit is not None and limit <= 0):
        raise ValueError(
            "Minimum size must be non-negative and limit must be positive"
        )
    root = normalize(directory)
    rules = load_exclusions(root)
    with open_directory(root):
        usage = shutil.disk_usage(root)
    files: list[FileRecord] = []
    largest: list[tuple[int, str, FileRecord]] = []
    errors: list[str] = []
    visited = matched = 0
    pending = [root]
    while pending:
        if cancel is not None and cancel.is_set():
            raise SafetyError("Scan cancelled")
        current = pending.pop()
        try:
            with open_directory(current) as fd, os.scandir(fd) as entries:
                for entry in entries:
                    if cancel is not None and cancel.is_set():
                        raise SafetyError("Scan cancelled")
                    path = current / entry.name
                    if rules.excludes(path):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(info.st_mode):
                            pending.append(path)
                        elif stat.S_ISREG(info.st_mode):
                            visited += 1
                            if info.st_size >= min_size:
                                matched += 1
                                record = FileRecord.from_stat(path, info)
                                if limit is None:
                                    files.append(record)
                                else:
                                    item = (
                                        record.size_bytes,
                                        str(path),
                                        record,
                                    )
                                    if len(largest) < limit:
                                        heapq.heappush(largest, item)
                                    else:
                                        heapq.heappushpop(largest, item)
                    except OSError as exc:
                        errors.append(f"{path}: {exc}")
        except OSError as exc:
            if current == root:
                raise
            errors.append(f"{current}: {exc}")
    if limit is not None:
        files = [item[2] for item in largest]
    files.sort(key=lambda file: (-file.size_bytes, str(file.path)))
    return ScanResult(
        root,
        tuple(files),
        DiskUsage(*usage),
        len(rules.paths),
        visited,
        matched,
        tuple(errors),
    )
