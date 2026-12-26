import argparse
import sys
from pathlib import Path
from typing import Sequence

from llfcleaner import __version__
from llfcleaner.cleaner import clean
from llfcleaner.filesystem import SafetyError, normalize
from llfcleaner.formatter import clean_data, render, scan_data
from llfcleaner.manifest import load_manifest, save_manifest
from llfcleaner.models import FileRecord
from llfcleaner.scanner import parse_size, scan


def size_argument(value: str) -> int:
    try:
        return parse_size(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def positive_integer(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Limit must be a positive integer"
        ) from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("Limit must be a positive integer")
    return number


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find large files on Linux and delete approved candidates."
    )
    parser.add_argument(
        "--version", action="version", version=f"llfcleaner {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command")
    for name in ("scan", "clean"):
        command = subparsers.add_parser(
            name, help=f"{name.capitalize()} large regular files"
        )
        command.add_argument(
            "directory", type=Path, help="Explicit scan directory"
        )
        command.add_argument(
            "--min-size",
            type=size_argument,
            required=name == "clean",
            default=100_000_000,
            help="Decimal B/KB/MB/GB/TB (scan default: 100MB)",
        )
        command.add_argument(
            "--limit",
            type=positive_integer,
            help="Return at most this many largest files",
        )
        command.add_argument(
            "--toon", action="store_true", help="Serialize results as TOON"
        )
        if name == "clean":
            command.add_argument(
                "--dry-run",
                action="store_true",
                help="Validate candidates without deleting",
            )
            command.add_argument(
                "--yes",
                action="store_true",
                help="Explicitly authorize deletion without prompting",
            )
            command.add_argument(
                "--save-manifest",
                type=Path,
                help="Save snapshots (requires --dry-run; new file only)",
            )
            command.add_argument(
                "--manifest",
                type=Path,
                help="Use only previously approved snapshots",
            )
    return parser


def confirm(files: Sequence[FileRecord]) -> bool:
    for file in files:
        print(
            f"  {str(file.path)!r} ({file.size_bytes} bytes)", file=sys.stderr
        )
    print(
        f"Permanently delete these {len(files)} files "
        f"({sum(file.size_bytes for file in files)} logical bytes)? [y/N] ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    return sys.stdin.readline().strip().lower() == "y"


def main(argv: Sequence[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    if not sys.platform.startswith("linux"):
        print("llfcleaner requires Linux.", file=sys.stderr)
        return 1
    if args.command is None:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            print(
                "TUI requires a terminal; use scan or clean --dry-run.",
                file=sys.stderr,
            )
            return 2
        from llfcleaner.app import CleanerApp

        CleanerApp().run()
        return 0
    if args.command == "clean":
        if args.save_manifest and (not args.dry_run or args.manifest):
            parser.error(
                "--save-manifest requires --dry-run "
                "and cannot be combined with --manifest"
            )
        if args.manifest and args.limit is not None:
            parser.error("--manifest cannot be combined with --limit")
    try:
        root = normalize(args.directory)
        if args.command == "scan":
            result = scan(root, args.min_size, args.limit)
            for error in result.errors:
                print(error, file=sys.stderr)
            print(render(scan_data(result), toon=args.toon))
            return 1 if result.errors else 0
        if args.manifest:
            files = load_manifest(args.manifest, root, args.min_size)
        else:
            scanned = scan(root, args.min_size, args.limit)
            if scanned.errors:
                raise SafetyError(
                    "Scan incomplete; cleanup refused: "
                    + "; ".join(scanned.errors)
                )
            files = scanned.files
        if not args.dry_run and files and not args.yes:
            if not sys.stdin.isatty():
                raise SafetyError(
                    "Non-interactive deletion requires --yes "
                    "after explicit approval"
                )
            if not confirm(files):
                print(render({"status": "cancelled"}, toon=args.toon))
                return 0
        cleaned = clean(
            root,
            files,
            dry_run=args.dry_run,
            confirmed=args.yes or not args.dry_run,
        )
        if args.save_manifest:
            if cleaned.errors:
                raise SafetyError(
                    "Cannot save a manifest when candidate validation fails"
                )
            save_manifest(
                args.save_manifest, root, args.min_size, cleaned.candidates
            )
        for error in cleaned.errors:
            print(error, file=sys.stderr)
        print(render(clean_data(cleaned), toon=args.toon))
        return 1 if cleaned.errors else 0
    except (OSError, ValueError, UnicodeError) as exc:
        print(str(exc), file=sys.stderr)
        if args.toon:
            print(render({"status": "error", "errors": [str(exc)]}, toon=True))
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
