from dataclasses import dataclass
from pathlib import Path

from llfcleaner.filesystem import (
    SafetyError,
    is_protected,
    is_within,
    normalize,
    read_regular,
)

CONFIG_NAME = ".llfcleanercfg"


@dataclass(frozen=True)
class Exclusions:
    paths: tuple[Path, ...]
    sources: tuple[Path, ...]

    def excludes(self, path: Path) -> bool:
        path = normalize(path)
        return (
            path.name == CONFIG_NAME
            or is_protected(path)
            or any(is_within(path, item) for item in self.paths)
        )

    def check_root(self, directory: Path) -> None:
        if self.excludes(directory):
            raise SafetyError(
                f"Scan directory is excluded or protected: {directory}"
            )


def load_exclusions(
    directory: Path, *, home: Path | None = None
) -> Exclusions:
    """Combine global and root-local rules; unreadable configs fail closed."""
    directory = normalize(directory)
    home = normalize(home if home is not None else Path.home())
    sources = tuple(
        dict.fromkeys((home / CONFIG_NAME, directory / CONFIG_NAME))
    )
    paths: list[Path] = []
    loaded: list[Path] = []
    for source in sources:
        try:
            text = read_regular(source)
        except FileNotFoundError:
            # A dangling config symlink must not be interpreted as missing.
            if source.is_symlink():
                raise SafetyError(
                    f"Configuration cannot be a symlink: {source}"
                )
            continue
        except (OSError, UnicodeError) as exc:
            raise SafetyError(
                f"Cannot read configuration {source}: {exc}"
            ) from exc
        loaded.append(source)
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "\x00" in line:
                raise SafetyError(f"Invalid configuration path in {source}")
            try:
                expanded = Path(line).expanduser()
            except RuntimeError as exc:
                raise SafetyError(
                    f"Invalid configuration path in {source}: {line!r}"
                ) from exc
            paths.append(
                normalize(
                    expanded
                    if expanded.is_absolute()
                    else source.parent / expanded
                )
            )
    result = Exclusions(tuple(dict.fromkeys(paths)), tuple(loaded))
    result.check_root(directory)
    return result
