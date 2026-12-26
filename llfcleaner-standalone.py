#!/usr/bin/env python3
"""Wyszukiwanie i usuwanie dużych plików. Linux, Python 3.10+, bez zależności.

Użycie:
  ./llfcleaner-standalone.py scan KATALOG [--min-size 100MB] [--limit 20]
  ./llfcleaner-standalone.py clean KATALOG --min-size 1GB [--dry-run] [--yes]

scan wyświetla pliki od największego. clean pyta o potwierdzenie (t lub tak).
--dry-run sprawdza pliki bez usuwania, również przy --yes.
--yes pozwala na usuwanie bez dodatkowego pytania.
--limit ogranicza liczbę wyników. Jednostki: B, KB, MB, GB, TB

Wykluczenia: ~/.llfcleanercfg i .llfcleanercfg w skanowanym katalogu.
Jeden plik lub katalog na wiersz; ścieżki bezwzględne, z ~ lub względne wobec
konfiguracji. Puste wiersze i komentarze # są pomijane. Bez globów. Wykluczone
poddrzewa są pomijane w całości; konfiguracje w podkatalogach nie są wczytywane.

Usuwanie jest nieodwracalne. Nie czyść katalogów modyfikowanych przez niezaufane
procesy: sprawdzanie metadanych i usuwanie nie są atomowe. Logiczny rozmiar
plików nie gwarantuje odzyskania takiej samej ilości miejsca.
"""

from __future__ import annotations

import argparse
import errno
import os
import re
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Sequence


@dataclass(frozen=True)
class File:
    path: Path
    size: int
    identity: tuple[int, ...]


CONFIG_NAME = ".llfcleanercfg"
PROTECTED = tuple(
    map(
        Path,
        "/bin /boot /dev /etc /lib /lib64 /proc /run /sbin /sys /usr /var/lib".split(),
    )
)


def normalize(path: str | Path) -> Path:
    absolute = os.path.abspath(os.path.expanduser(path))
    return Path("/" + absolute.lstrip("/"))


def error_message(error: Exception) -> str:
    if isinstance(error, OSError):
        message = {
            errno.ENOENT: "Nie ma takiego pliku lub katalogu",
            errno.EACCES: "Brak uprawnień dostępu",
            errno.ENOTDIR: "Ścieżka nie prowadzi do katalogu",
            errno.ELOOP: "Wykryto dowiązanie symboliczne lub pętlę dowiązań",
        }.get(error.errno, f"Błąd systemowy (kod: {error.errno})")
        return f"{message}: {error.filename!r}" if error.filename else message
    if isinstance(error, UnicodeError):
        return "Nieprawidłowe kodowanie tekstu; wymagane jest UTF-8"
    if isinstance(error, RuntimeError):
        return "Nie można rozwinąć ścieżki zaczynającej się od ~"
    return str(error)


@contextmanager
def directory_fd(path: Path, *, readable: bool = False) -> Iterator[int]:
    """Otwórz katalog bez podążania za dowiązaniami w całej ścieżce."""
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            next_fd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        if readable:
            next_fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


def excluded(path: Path, rules: Iterable[Path]) -> bool:
    return path.name == CONFIG_NAME or any(
        path == rule or rule in path.parents for rule in (*PROTECTED, *rules)
    )


def load_rules(root: Path) -> tuple[Path, ...]:
    """Połącz wykluczenia globalne i lokalne; błędna konfiguracja blokuje pracę."""
    rules: set[Path] = set()
    for source in {normalize(Path.home()) / CONFIG_NAME, root / CONFIG_NAME}:
        try:
            with directory_fd(source.parent) as parent_fd:
                try:
                    fd = os.open(
                        source.name,
                        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                        dir_fd=parent_fd,
                    )
                except FileNotFoundError:
                    continue
                with os.fdopen(fd, encoding="utf-8") as config:
                    if not stat.S_ISREG(os.fstat(config.fileno()).st_mode):
                        raise ValueError("Konfiguracja musi być zwykłym plikiem")
                    for line in config:
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if "\x00" in line:
                            raise ValueError("Ścieżka w konfiguracji zawiera znak NUL")
                        rules.add(normalize(source.parent / Path(line).expanduser()))
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError(
                f"Nie można wczytać konfiguracji {str(source)!r}: "
                f"{error_message(error)}"
            ) from error
    if excluded(root, rules):
        raise ValueError(f"Katalog jest wykluczony lub chroniony: {str(root)!r}")
    return tuple(rules)


def fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_mode,
        info.st_nlink,
    )


def scan(root: Path, minimum: int, limit: int | None) -> tuple[list[File], list[str]]:
    rules = load_rules(root)
    files: list[File] = []
    errors: list[str] = []
    pending = [root]
    while pending:
        current = pending.pop()
        try:
            with directory_fd(current, readable=True) as fd, os.scandir(fd) as entries:
                for entry in entries:
                    path = current / entry.name
                    if excluded(path, rules):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(info.st_mode):
                            pending.append(path)
                        elif stat.S_ISREG(info.st_mode) and info.st_size >= minimum:
                            files.append(File(path, info.st_size, fingerprint(info)))
                    except OSError as error:
                        errors.append(f"{str(path)!r}: {error_message(error)}")
        except OSError as error:
            if current == root:
                raise
            errors.append(f"{str(current)!r}: {error_message(error)}")
    return sorted(files, key=lambda file: (-file.size, str(file.path)))[:limit], errors


def clean(root: Path, files: Sequence[File], *, dry_run: bool, confirmed: bool) -> int:
    """Sprawdź zatwierdzone pliki przed usunięciem; zwróć liczbę błędów."""
    if not dry_run and not confirmed:
        raise ValueError("Usuwanie wymaga wyraźnego potwierdzenia")
    load_rules(root)
    failures = deleted = deleted_size = 0
    try:
        for file in files:
            try:
                path = file.path
                if path != normalize(path) or root not in path.parents:
                    raise ValueError(f"Plik jest poza skanowanym katalogiem: {path!s}")
                if excluded(path, load_rules(root)):
                    raise ValueError(
                        f"Plik jest wykluczony lub chroniony: {str(path)!r}"
                    )
                with directory_fd(path.parent) as fd:
                    with directory_fd(path.parent) as check_fd:
                        if not os.path.samestat(os.fstat(fd), os.fstat(check_fd)):
                            raise ValueError(
                                f"Katalog nadrzędny uległ zmianie: {path.parent!s}"
                            )
                    info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
                    if (
                        not stat.S_ISREG(info.st_mode)
                        or fingerprint(info) != file.identity
                    ):
                        raise ValueError(f"Plik zmienił się od podglądu: {str(path)!r}")
                    if not dry_run:
                        os.unlink(path.name, dir_fd=fd)
                        deleted += 1
                        deleted_size += file.size
            except (OSError, ValueError) as error:
                failures += 1
                print(error_message(error), file=sys.stderr)
    finally:
        if not dry_run:
            print(
                f"Usunięto: {deleted} plików, rozmiar logiczny: {deleted_size} bajtów"
            )
    return failures


def parse_size(value: str) -> int:
    match = re.fullmatch(r"\s*(\d+)(?:\.(\d+))?\s*(B|KB|MB|GB|TB)?\s*", value, re.I)
    if not match:
        raise argparse.ArgumentTypeError("Podaj rozmiar, np. 100MB lub 1.5GB")
    fraction = match[2] or ""
    factor = 1000 ** ("B", "KB", "MB", "GB", "TB").index((match[3] or "B").upper())
    size, remainder = divmod(int(match[1] + fraction) * factor, 10 ** len(fraction))
    if remainder:
        raise argparse.ArgumentTypeError("Rozmiar musi oznaczać całe bajty")
    return size


def positive_integer(value: str) -> int:
    try:
        number = int(value)
        if number > 0:
            return number
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Limit musi być dodatni")


def parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        add_help=False, exit_on_error=False, allow_abbrev=False
    )
    parser.add_argument("command", nargs="?")
    parser.add_argument("directory", nargs="?", type=Path)
    parser.add_argument("--min-size")
    parser.add_argument("--limit")
    for option in ("--dry-run", "--yes", "--help"):
        parser.add_argument(option, action="store_true")
    parser.add_argument("-h", dest="help", action="store_true")
    try:
        args, unknown = parser.parse_known_intermixed_args(argv)
    except argparse.ArgumentError as error:
        raise ValueError(
            f"Niepoprawne użycie opcji {error.argument_name}; użyj --help"
        ) from error
    if args.help:
        print(__doc__)
        raise SystemExit(0)
    if unknown:
        raise ValueError(f"Nieznane argumenty: {unknown!r}")
    if args.command not in {"scan", "clean"} or args.directory is None:
        raise ValueError("Podaj polecenie scan lub clean oraz katalog; użyj --help")
    if args.command == "scan" and (args.dry_run or args.yes):
        raise ValueError("Opcje --dry-run i --yes dotyczą polecenia clean")
    if args.command == "clean" and args.min_size is None:
        raise ValueError("Polecenie clean wymaga --min-size")
    args.min_size = (
        parse_size(args.min_size) if args.min_size is not None else 100_000_000
    )
    args.limit = positive_integer(args.limit) if args.limit is not None else None
    return args


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = parse_arguments(argv)
    except (ValueError, argparse.ArgumentTypeError) as error:
        print(f"Błędne argumenty: {error}", file=sys.stderr)
        return 2
    if not sys.platform.startswith("linux"):
        print("Ten skrypt wymaga Linuksa.", file=sys.stderr)
        return 1
    try:
        root = normalize(args.directory)
        files, errors = scan(root, args.min_size, args.limit)
        for error in errors:
            print(error, file=sys.stderr)
        for file in files:
            print(f"{file.size:>15,} bajtów  {str(file.path)!r}")
        print(
            f"Znaleziono: {len(files)} plików, "
            f"rozmiar logiczny: {sum(file.size for file in files)} bajtów"
        )
        if args.command == "scan":
            return int(bool(errors))
        if errors:
            raise ValueError("Skanowanie niepełne; usuwanie zostało zablokowane")
        if not files:
            return 0
        confirmed = args.yes
        if not args.dry_run and not confirmed:
            if not sys.stdin.isatty():
                raise ValueError("Usuwanie bez interakcji wymaga --yes")
            print(
                "Usuwanie jest nieodwracalne. Usunąć te pliki? [t/N] ",
                end="",
                file=sys.stderr,
                flush=True,
            )
            confirmed = sys.stdin.readline().strip().casefold() in {"t", "tak"}
            if not confirmed:
                print("Anulowano.")
                return 0
        failures = clean(root, files, dry_run=args.dry_run, confirmed=confirmed)
        if args.dry_run:
            print("Podgląd: nie usunięto żadnych plików.")
        return int(bool(failures))
    except (OSError, ValueError, RuntimeError) as error:
        print(error_message(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Przerwano.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
