from datetime import datetime, timezone
from typing import Any

from toon_format import encode

from llfcleaner.models import CleanResult, FileRecord, ScanResult


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{value:.1f} {unit}"
        value /= 1000
    raise AssertionError("Unreachable")


def file_data(file: FileRecord) -> dict[str, Any]:
    return {
        "path": str(file.path),
        "size_bytes": file.size_bytes,
        "modified_at": datetime.fromtimestamp(
            file.mtime_ns / 1_000_000_000, timezone.utc
        ).isoformat(),
    }


def scan_data(result: ScanResult) -> dict[str, Any]:
    return {
        "status": "partial" if result.errors else "success",
        "directory": str(result.directory),
        "total_files": len(result.files),
        "total_size_bytes": result.total_size_bytes,
        "visited_files": result.visited_files,
        "matched_files": result.matched_files,
        "exclusions": result.exclusions,
        "disk": {
            "total_bytes": result.disk.total,
            "used_bytes": result.disk.used,
            "free_bytes": result.disk.free,
        },
        "files": [file_data(file) for file in result.files],
        "errors": list(result.errors),
    }


def clean_data(result: CleanResult) -> dict[str, Any]:
    return {
        "status": "partial" if result.errors else "success",
        "dry_run": result.dry_run,
        "deleted_files": len(result.deleted),
        "candidate_size_bytes": result.candidate_size_bytes,
        "deleted_size_bytes": result.deleted_size_bytes,
        "candidates": [file_data(file) for file in result.candidates],
        "deleted": [file_data(file) for file in result.deleted],
        "errors": result.errors,
    }


def render(data: dict[str, Any], *, toon: bool = False) -> str:
    """Produce machine-readable TOON or plain text with escaped file names."""
    if toon:
        return encode(data)
    lines = [f"Status: {data['status']}"]
    if "directory" in data:
        lines.append(f"Directory: {data['directory']!r}")
    for file in data.get("files", data.get("candidates", [])):
        lines.append(
            f"{format_size(file['size_bytes']):>12}  {file['path']!r}"
            f"  {file['modified_at']}"
        )
    if "total_files" in data:
        lines.append(
            f"Files: {data['total_files']} / {data['matched_files']} matches; "
            f"logical size: {format_size(data['total_size_bytes'])}"
        )
        disk = data["disk"]
        lines.append(
            f"Disk: {format_size(disk['used_bytes'])} used / "
            f"{format_size(disk['total_bytes'])} total; "
            f"{format_size(disk['free_bytes'])} free"
        )
        lines.append(f"Exclusion paths: {data['exclusions']}")
    if "deleted_files" in data:
        lines.append(
            f"Dry run: {data['dry_run']}; "
            f"deleted files: {data['deleted_files']}"
        )
        lines.append(
            "Candidate logical size: "
            f"{format_size(data['candidate_size_bytes'])}; "
            f"deleted logical size: {format_size(data['deleted_size_bytes'])}"
        )
        lines.append("Logical sizes do not guarantee recovered disk space.")
    return "\n".join(lines)
