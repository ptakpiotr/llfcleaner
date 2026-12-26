from pathlib import Path
from typing import Callable

from toon_format import decode

from llfcleaner.cleaner import clean
from llfcleaner.formatter import clean_data, render, scan_data
from llfcleaner.scanner import scan


def test_toon_roundtrip_unusual_names(
    make_file: Callable[[str, int], Path],
) -> None:
    file = make_file('odd,"name\n日本語: [x]', 10)
    scanned = scan(file.parent, 0)
    data = scan_data(scanned)
    assert decode(render(data, toon=True)) == data
    assert data["files"][0]["path"] == str(file)
    preview = clean_data(clean(file.parent, scanned.files, dry_run=True))
    assert decode(render(preview, toon=True)) == preview
    assert preview["deleted_files"] == 0
    assert "\\n" in render(data)


def test_empty_toon(tmp_path: Path) -> None:
    data = scan_data(scan(tmp_path, 0))
    assert decode(render(data, toon=True)) == data
    assert data["files"] == []
