import io
import json
import os
import sys
from pathlib import Path
from typing import Callable

import pytest
from toon_format import decode

from llfcleaner.cli import main
from llfcleaner.manifest import load_manifest


def test_scan_and_dry_run_toon(
    make_file: Callable[[str, int], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    file = make_file("file", 20)
    assert main(["scan", str(file.parent), "--min-size", "1B", "--toon"]) == 0
    output = capsys.readouterr()
    assert not output.err
    assert decode(output.out)["total_files"] == 1
    assert (
        main(
            [
                "clean",
                str(file.parent),
                "--min-size",
                "1B",
                "--dry-run",
                "--yes",
                "--toon",
            ]
        )
        == 0
    )
    data = decode(capsys.readouterr().out)
    assert data["deleted_files"] == 0 and file.exists()


def test_noninteractive_cleanup_refused(
    make_file: Callable[[str, int], Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    file = make_file("file", 20)
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    assert main(["clean", str(file.parent), "--min-size", "1", "--toon"]) == 1
    output = capsys.readouterr()
    assert "--yes" in output.err
    assert decode(output.out)["status"] == "error"
    assert file.exists()


@pytest.mark.parametrize("answer", ["n\n", "\n", "y\n"])
def test_interactive_confirmation(
    make_file: Callable[[str, int], Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answer: str,
) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    file = make_file("file", 20)
    monkeypatch.setattr(sys, "stdin", Terminal(answer))
    assert main(["clean", str(file.parent), "--min-size", "1"]) == 0
    output = capsys.readouterr()
    assert repr(str(file)) in output.err
    assert file.exists() == (answer != "y\n")


@pytest.mark.parametrize(
    "args",
    [
        ["clean", "/tmp"],
        ["clean", "--min-size", "1"],
        ["scan", "/tmp", "--min-size", "bad"],
        ["scan", "/tmp", "--limit", "0"],
        ["clean", "/tmp", "--min-size", "1", "--save-manifest", "m.json"],
        [
            "clean",
            "/tmp",
            "--min-size",
            "1",
            "--manifest",
            "m.json",
            "--limit",
            "1",
        ],
    ],
)
def test_argument_errors(args: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2


def test_approved_manifest_never_adds_new_files(
    make_file: Callable[[str, int], Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    approved = make_file("approved", 20)
    manifest = tmp_path / "approval.json"
    common = ["clean", str(approved.parent), "--min-size", "1"]
    assert main([*common, "--dry-run", "--save-manifest", str(manifest)]) == 0
    new = make_file("new", 30)
    assert main([*common, "--yes", "--manifest", str(manifest)]) == 0
    assert not approved.exists() and new.exists()
    capsys.readouterr()


def test_changed_manifest_candidate_not_deleted(
    make_file: Callable[[str, int], Path], tmp_path: Path
) -> None:
    file = make_file("file", 20)
    manifest = tmp_path / "approval.json"
    common = ["clean", str(file.parent), "--min-size", "1"]
    assert main([*common, "--dry-run", "--save-manifest", str(manifest)]) == 0
    before = file.stat()
    file.write_bytes(b"y" * 20)
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    assert main([*common, "--yes", "--manifest", str(manifest)]) == 1
    assert file.exists()


def test_manifest_validation_and_no_overwrite(
    make_file: Callable[[str, int], Path], tmp_path: Path
) -> None:
    file = make_file("file", 20)
    manifest = tmp_path / "approval.json"
    args = [
        "clean",
        str(file.parent),
        "--min-size",
        "1",
        "--dry-run",
        "--save-manifest",
        str(manifest),
    ]
    assert main(args) == 0
    before = manifest.read_bytes()
    assert main(args) == 1
    assert manifest.read_bytes() == before
    with pytest.raises(ValueError):
        load_manifest(manifest, file.parent, 2)
    data = json.loads(before)
    data["files"][0]["size_bytes"] = True
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_manifest(manifest, file.parent, 1)


def test_exclusions_all_cli_modes(
    make_file: Callable[[str, int], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    file = make_file("private", 20)
    (file.parent / ".llfcleanercfg").write_text("private\n", encoding="utf-8")
    for args in (["scan"], ["clean", "--dry-run"], ["clean", "--yes"]):
        assert (
            main([*args, str(file.parent), "--min-size", "0", "--toon"]) == 0
        )
        data = decode(capsys.readouterr().out)
        assert not data.get("files", data.get("candidates"))
        assert str(file) not in str(data)
    assert file.exists()
