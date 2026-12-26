import os
from dataclasses import replace
from pathlib import Path
from typing import Callable

import pytest

from llfcleaner.cleaner import clean
from llfcleaner.config import CONFIG_NAME
from llfcleaner.filesystem import SafetyError
from llfcleaner.models import FileRecord
from llfcleaner.scanner import scan


def test_confirmation_dry_run_and_exact_selection(
    make_file: Callable[[str, int], Path],
) -> None:
    first = make_file("first", 10)
    other = make_file("other", 5)
    root = first.parent
    record = scan(root, 0).files[0]
    with pytest.raises(SafetyError):
        clean(root, [record])
    before = first.stat()
    preview = clean(root, [record], dry_run=True, confirmed=True)
    assert not preview.deleted and not preview.errors
    assert first.stat() == before
    result = clean(root, [record], confirmed=True)
    assert result.deleted_size_bytes == 10
    assert not first.exists() and other.exists()


@pytest.mark.parametrize(
    "change", ["content", "replacement", "symlink", "directory"]
)
def test_changed_files_are_refused(
    make_file: Callable[[str, int], Path], change: str
) -> None:
    file = make_file("file", 16)
    snapshot = scan(file.parent, 0).files[0]
    if change == "content":
        file.write_bytes(b"y" * 16)
        os.utime(
            file, ns=(snapshot.mtime_ns, snapshot.mtime_ns + 1_000_000_000)
        )
    else:
        if change == "replacement":
            file.rename(file.with_suffix(".old"))
            file.write_bytes(b"x" * 16)
        else:
            file.unlink()
            if change == "symlink":
                target = make_file("target", 16)
                file.symlink_to(target)
            else:
                file.mkdir()
    result = clean(file.parent, [snapshot], confirmed=True)
    assert result.errors and not result.deleted
    assert file.exists()


@pytest.mark.parametrize("dry_run", [False, True])
def test_current_rules_apply_to_direct_candidates(
    make_file: Callable[[str, int], Path], dry_run: bool
) -> None:
    file = make_file("private/file", 5)
    root = file.parent.parent
    snapshot = scan(root, 0).files[0]
    (root / CONFIG_NAME).write_text("private\n", encoding="utf-8")
    result = clean(root, [snapshot], dry_run=dry_run, confirmed=True)
    assert file.exists() and result.errors
    assert not result.candidates and not result.deleted


def test_config_itself_cannot_be_deleted(tmp_path: Path) -> None:
    config = tmp_path / CONFIG_NAME
    config.write_text("# rules\n", encoding="utf-8")
    snapshot = FileRecord.from_stat(config, config.stat())
    result = clean(tmp_path, [snapshot], confirmed=True)
    assert result.errors and config.exists()


def test_symlink_ancestor_is_rejected(
    make_file: Callable[[str, int], Path], tmp_path: Path
) -> None:
    file = make_file("parent/file", 5)
    root = file.parent.parent
    snapshot = scan(root, 0).files[0]
    moved = tmp_path / "moved"
    file.parent.rename(moved)
    file.parent.symlink_to(moved, target_is_directory=True)
    result = clean(root, [snapshot], confirmed=True)
    assert result.errors and not result.deleted
    assert (moved / file.name).exists()


def test_escaped_and_protected_candidates(
    make_file: Callable[[str, int], Path], tmp_path: Path
) -> None:
    file = make_file("file", 5)
    snapshot = scan(file.parent, 0).files[0]
    for path in (tmp_path / "outside", Path("/etc/llfcleaner-test")):
        result = clean(
            file.parent, [replace(snapshot, path=path)], confirmed=True
        )
        assert result.errors and not result.deleted
    assert file.exists()
    with pytest.raises(SafetyError):
        clean("/etc", [], confirmed=True)


def test_unlink_error_is_reported(
    make_file: Callable[[str, int], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    file = make_file("file", 5)
    snapshot = scan(file.parent, 0).files[0]

    def deny(*args: object, **kwargs: object) -> None:
        raise PermissionError("test unlink denied")

    monkeypatch.setattr(os, "unlink", deny)
    result = clean(file.parent, [snapshot], confirmed=True)
    assert result.errors and not result.deleted and file.exists()


def test_rules_reloaded_between_files(
    make_file: Callable[[str, int], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = make_file("first", 10)
    second = make_file("second", 5)
    records = scan(first.parent, 0).files
    original = os.unlink

    def update_config(path: str, *, dir_fd: int | None = None) -> None:
        original(path, dir_fd=dir_fd)
        (first.parent / CONFIG_NAME).write_text("second\n", encoding="utf-8")

    monkeypatch.setattr(os, "unlink", update_config)
    result = clean(first.parent, records, confirmed=True)
    assert len(result.deleted) == 1 and result.errors
    assert second.exists()
