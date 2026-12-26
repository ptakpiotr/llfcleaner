import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class FileRecord:
    path: Path
    size_bytes: int
    device: int
    inode: int
    mtime_ns: int
    ctime_ns: int
    mode: int
    links: int

    @classmethod
    def from_stat(cls, path: Path, info: os.stat_result) -> "FileRecord":
        return cls(
            path,
            info.st_size,
            info.st_dev,
            info.st_ino,
            info.st_mtime_ns,
            info.st_ctime_ns,
            info.st_mode,
            info.st_nlink,
        )


@dataclass(frozen=True)
class DiskUsage:
    total: int
    used: int
    free: int


@dataclass(frozen=True)
class ScanResult:
    directory: Path
    files: tuple[FileRecord, ...]
    disk: DiskUsage
    exclusions: int
    visited_files: int
    matched_files: int
    errors: tuple[str, ...] = ()

    @property
    def total_size_bytes(self) -> int:
        return sum(file.size_bytes for file in self.files)


@dataclass
class CleanResult:
    dry_run: bool
    candidates: list[FileRecord] = field(default_factory=list)
    deleted: list[FileRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def candidate_size_bytes(self) -> int:
        return sum(file.size_bytes for file in self.candidates)

    @property
    def deleted_size_bytes(self) -> int:
        return sum(file.size_bytes for file in self.deleted)
