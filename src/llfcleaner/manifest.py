"""Persist exact candidate snapshots for approval across CLI invocations."""

import json
import os
from dataclasses import asdict, fields
from pathlib import Path
from typing import Sequence

from llfcleaner.filesystem import (
    SafetyError,
    is_within,
    normalize,
    open_directory,
    read_regular,
)
from llfcleaner.models import FileRecord


def save_manifest(
    path: str | Path,
    directory: Path,
    min_size: int,
    files: Sequence[FileRecord],
) -> None:
    """Create a private manifest; never overwrite an existing file."""
    destination = normalize(path)
    data = {
        "version": 1,
        "directory": str(directory),
        "min_size_bytes": min_size,
        "files": [{**asdict(file), "path": str(file.path)} for file in files],
    }
    with open_directory(destination.parent) as fd:
        target = os.open(
            destination.name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=fd,
        )
        with os.fdopen(target, "w", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=True, indent=2)
            output.write("\n")


def load_manifest(
    path: str | Path, directory: Path, min_size: int
) -> tuple[FileRecord, ...]:
    """Reject malformed snapshots without adding new candidates."""
    try:
        data = json.loads(read_regular(normalize(path)))
        if (
            not isinstance(data, dict)
            or type(data.get("version")) is not int
            or data["version"] != 1
            or data.get("directory") != str(directory)
            or type(data.get("min_size_bytes")) is not int
            or data["min_size_bytes"] != min_size
            or not isinstance(data.get("files"), list)
        ):
            raise ValueError(
                "Manifest does not match directory and minimum size"
            )
        records: list[FileRecord] = []
        seen: set[Path] = set()
        keys = {field.name for field in fields(FileRecord)}
        for item in data["files"]:
            if not isinstance(item, dict) or set(item) != keys:
                raise ValueError("Invalid candidate fields")
            if not isinstance(item["path"], str):
                raise ValueError("Invalid candidate path")
            candidate = Path(item["path"])
            if (
                not candidate.is_absolute()
                or candidate != normalize(candidate)
                or not is_within(candidate, directory)
                or candidate == directory
                or candidate in seen
            ):
                raise ValueError("Invalid or duplicate candidate path")
            if any(
                type(value) is not int or value < 0
                for key, value in item.items()
                if key != "path"
            ):
                raise ValueError("Invalid candidate metadata")
            if item["size_bytes"] < min_size:
                raise ValueError("Candidate is below the minimum size")
            records.append(FileRecord(**{**item, "path": candidate}))
            seen.add(candidate)
        return tuple(records)
    except (ValueError, TypeError, UnicodeError) as exc:
        raise SafetyError(f"Invalid manifest: {exc}") from exc
