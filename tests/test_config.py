from pathlib import Path
from typing import Callable

import pytest

from llfcleaner.config import CONFIG_NAME, load_exclusions
from llfcleaner.filesystem import SafetyError
from llfcleaner.scanner import scan


def test_union_relative_absolute_spaces_and_tilde(
    tmp_path: Path, isolated_home: Path, make_file: Callable[[str, int], Path]
) -> None:
    kept = make_file("workshop/file", 5)
    work = make_file("work/secret", 5)
    spaced = make_file("with spaces/file", 5)
    personal = isolated_home / "personal"
    (isolated_home / CONFIG_NAME).write_text(
        f"# global\n\n{work.parent}\n~/personal\n", encoding="utf-8"
    )
    root = kept.parent.parent
    (root / CONFIG_NAME).write_text(
        "with spaces\n./unused/../other\n", encoding="utf-8"
    )
    rules = load_exclusions(root)
    assert rules.excludes(work)
    assert rules.excludes(spaced)
    assert rules.excludes(personal)
    assert not rules.excludes(kept)
    assert [file.path for file in scan(root, 0).files] == [kept]
    assert len(rules.sources) == 2


def test_home_config_is_loaded_once(isolated_home: Path) -> None:
    (isolated_home / CONFIG_NAME).write_text("saved\n", encoding="utf-8")
    rules = load_exclusions(isolated_home)
    assert len(rules.sources) == 1
    assert len(rules.paths) == 1


def test_excluded_root_is_rejected(
    tmp_path: Path, isolated_home: Path
) -> None:
    (isolated_home / CONFIG_NAME).write_text(str(tmp_path), encoding="utf-8")
    with pytest.raises(SafetyError, match="excluded"):
        scan(tmp_path, 0)


def test_config_errors_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import llfcleaner.config as config

    def denied(path: Path) -> str:
        raise PermissionError("test denied")

    monkeypatch.setattr(config, "read_regular", denied)
    with pytest.raises(SafetyError, match="Cannot read configuration"):
        scan(tmp_path, 0)


def test_invalid_tilde_is_reported(tmp_path: Path) -> None:
    (tmp_path / CONFIG_NAME).write_text(
        "~llfcleaner-nonexistent-account/files\n", encoding="utf-8"
    )
    with pytest.raises(SafetyError, match="Invalid configuration path"):
        scan(tmp_path, 0)


@pytest.mark.parametrize("kind", ["symlink", "directory", "invalid", "fifo"])
def test_invalid_config(tmp_path: Path, kind: str) -> None:
    import os

    config = tmp_path / CONFIG_NAME
    if kind == "symlink":
        config.symlink_to(tmp_path / "missing")
    elif kind == "directory":
        config.mkdir()
    elif kind == "fifo":
        os.mkfifo(config)
    else:
        config.write_bytes(b"\xff")
    with pytest.raises((SafetyError, OSError)):
        scan(tmp_path, 0)


def test_excluded_subtree_is_never_opened(
    make_file: Callable[[str, int], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import llfcleaner.scanner as scanner

    file = make_file("hidden/secret", 5)
    root = file.parent.parent
    (root / CONFIG_NAME).write_text("hidden\n", encoding="utf-8")
    opened: list[Path] = []
    original = scanner.open_directory

    def track(path: Path) -> object:
        opened.append(path)
        return original(path)

    monkeypatch.setattr(scanner, "open_directory", track)
    assert not scan(root, 0).files
    assert file.parent not in opened


def test_nested_configs_are_protected_but_not_loaded(
    make_file: Callable[[str, int], Path],
) -> None:
    file = make_file("nested/keep", 5)
    (file.parent / CONFIG_NAME).write_text("keep\n", encoding="utf-8")
    assert [record.path for record in scan(file.parent.parent, 0).files] == [
        file
    ]
