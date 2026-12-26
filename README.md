# llfcleaner

**Linux-native. Terminal-first. Agent-friendly.**

Find large files and review them before permanent deletion, using a terminal UI
or CLI. Supports size filters, exclusions, dry runs, and TOON output for agents.

## Installation

Requires Linux, Python 3.12+, and [uv](https://docs.astral.sh/uv/).
From a checkout:

```bash
uv tool install .
llfcleaner
```

You can also install a wheel downloaded from GitHub Releases with
`uv tool install ./llfcleaner-0.1.0-py3-none-any.whl`.

## Usage

Run `llfcleaner` to open the TUI. Choose a directory and minimum size, then scan.
Use the filter and sorting controls to browse results, Space to select files,
and D to review deletion. Cancel is selected by default. Q exits.

```bash
llfcleaner scan ~/Downloads --min-size 100MB
llfcleaner scan ~ --limit 20
llfcleaner clean ~/Downloads --min-size 1GB --dry-run
llfcleaner clean ~/Downloads --min-size 1GB
llfcleaner scan ~/Downloads --min-size 1GB --toon
llfcleaner --help
```

Units are decimal: 1 KB = 1000 bytes; B, KB, MB, GB, and TB are supported.
Scan defaults to 100MB. Clean requires a directory and `--min-size`.
Deletion requires confirmation or `--yes`; `--dry-run` takes precedence over
`--yes` and leaves scanned files unchanged.

## Exclusions

Add one literal path per line to `~/.llfcleanercfg` or `.llfcleanercfg` in the
scan directory. Both apply; local rules cannot override global exclusions.

```text
# Keep these files and directories
~/Documents
important backup.tar.gz
./keep
```

Paths may be absolute, start with `~`, or be relative to the config file.
Blank lines and `#` comments are ignored; glob patterns are unsupported.
Excluded directories are skipped entirely. Config files are protected, and
unreadable or invalid configurations stop the operation.
See [examples/.llfcleanercfg.example](examples/.llfcleanercfg.example).

## Agents and exact approval

Use `--toon` for structured output. The [Agent Skill](skills/llfcleaner/SKILL.md)
documents the workflow and output format. To preserve an exact preview across
invocations, save a private manifest outside the scanned directory:

```bash
llfcleaner clean ~/Downloads --min-size 1GB --dry-run \
  --save-manifest /tmp/downloads-review.manifest.json --toon

# After explicit approval of the preview:
llfcleaner clean ~/Downloads --min-size 1GB \
  --manifest /tmp/downloads-review.manifest.json --yes --toon
```

Keep the manifest unchanged. Only its candidates are considered; changed or newly
excluded files are refused. Diagnostics go to stderr, results to stdout.
Exit codes: 0 success/cancellation, 1 failure or partial operation,
2 argument errors or non-interactive TUI, 130 interruption.

## Safety

Deletion is permanent. Symlinks, special files, configuration files, and critical
system directories are protected. Metadata and exclusions are rechecked before
deletion. Validation and deletion are not atomic; avoid directories being modified
by untrusted processes. Logical file sizes do not guarantee recovered disk space.

## Development

```bash
uv sync --locked
uv run pytest
uv build
```

Tests use isolated temporary files. CI runs tests and builds packages; matching
`v*` tags trigger GitHub Releases. Licensed under [MIT](LICENSE).
