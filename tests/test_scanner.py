import os
from pathlib import Path
from typing import Callable

import pytest

from llfcleaner.scanner import parse_size, scan


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        ("1 B", 1),
        ("1.5kb", 1500),
        ("1MB", 1_000_000),
        ("2 GB", 2_000_000_000),
        ("1TB", 1_000_000_000_000),
    ],
)
def test_sizes(text: str, expected: int) -> None:
    assert parse_size(text) == expected


@pytest.mark.parametrize(
    "text", ["-1", "nan", "inf", "1XB", "1.1B", "", "1MiB"]
)
def test_invalid_sizes(text: str) -> None:
    with pytest.raises(ValueError):
        parse_size(text)


def test_scan_sort_filter_limit(make_file: Callable[[str, int], Path]) -> None:
    small = make_file("small", 5)
    medium = make_file("sub/medium", 10)
    large = make_file("large", 20)
    result = scan(small.parent, 10)
    assert [file.path for file in result.files] == [large, medium]
    assert result.total_size_bytes == 30
    assert result.visited_files == 3
    assert result.matched_files == 2
    assert result.files[0].mtime_ns == large.stat().st_mtime_ns
    assert 0 < result.disk.used + result.disk.free <= result.disk.total
    limited = scan(small.parent, 0, 1)
    assert [file.path for file in limited.files] == [large]
    assert limited.matched_files == 3


def test_empty_and_invalid_root(tmp_path: Path) -> None:
    assert scan(tmp_path, 0).files == ()
    with pytest.raises(OSError):
        scan(tmp_path / "missing", 0)
    with pytest.raises(ValueError):
        scan(tmp_path, limit=0)


def test_symlinks_special_files_and_linked_root(
    make_file: Callable[[str, int], Path], tmp_path: Path
) -> None:
    file = make_file("real", 10)
    (file.parent / "link").symlink_to(file)
    (file.parent / "loop").symlink_to(file.parent, target_is_directory=True)
    os.mkfifo(file.parent / "pipe")
    assert [item.path for item in scan(file.parent, 0).files] == [file]
    alias = tmp_path / "alias"
    alias.symlink_to(file.parent, target_is_directory=True)
    with pytest.raises((OSError, ValueError)):
        scan(alias, 0)


def test_access_failure_is_reported(
    make_file: Callable[[str, int], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import llfcleaner.scanner as scanner

    file = make_file("blocked/file", 5)
    original = scanner.open_directory

    def restricted(path: Path) -> object:
        if path == file.parent:
            raise PermissionError("test permission denied")
        return original(path)

    monkeypatch.setattr(scanner, "open_directory", restricted)
    result = scan(file.parent.parent, 0)
    assert not result.files
    assert "permission denied" in result.errors[0]
