import asyncio
from datetime import datetime, timezone
from pathlib import Path
from threading import Event

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    LoadingIndicator,
    ProgressBar,
    Select,
    Static,
)

from llfcleaner import __version__
from llfcleaner.cleaner import clean
from llfcleaner.formatter import format_size
from llfcleaner.models import FileRecord, ScanResult
from llfcleaner.scanner import parse_size, scan


class ConfirmDelete(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmDelete { align: center middle; }
    ConfirmDelete > Vertical { width: 85%; height: 80%; border: thick $error;
        background: $surface; padding: 1 2; }
    ConfirmDelete VerticalScroll { height: 1fr; margin: 1 0; }
    ConfirmDelete Horizontal { height: auto; align-horizontal: right; }
    ConfirmDelete Button { margin-left: 1; }
    """
    AUTO_FOCUS = "#cancel"
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, files: tuple[FileRecord, ...]) -> None:
        super().__init__()
        self.files = files

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Permanently delete selected files?")
            total = sum(file.size_bytes for file in self.files)
            yield Static(
                f"{len(self.files)} files · {format_size(total)} logical size"
            )
            yield Static(
                "This cannot be undone. Disk space recovered may differ."
            )
            with VerticalScroll():
                for file in self.files:
                    yield Static(
                        f"{str(file.path)!r} · {format_size(file.size_bytes)}",
                        markup=False,
                    )
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button(
                    "Delete files", id="confirm-delete", variant="error"
                )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-delete")

    def action_cancel(self) -> None:
        self.dismiss(False)


class CleanerApp(App[None]):
    """Browse large files and approve an exact selection before deletion."""

    TITLE = "llfcleaner"
    SUB_TITLE = __version__
    CSS_PATH = "styles.tcss"
    BINDINGS = [
        Binding("s", "scan", "Scan"),
        Binding("space", "toggle", "Select"),
        Binding("ctrl+a", "select_visible", "Select visible"),
        Binding("d", "delete", "Delete"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, directory: Path | None = None) -> None:
        super().__init__()
        self.initial_directory = directory or Path.home() / "Downloads"
        self.result: ScanResult | None = None
        self.selected: set[Path] = set()
        self.visible_files: list[FileRecord] = []
        self.busy = False
        self.cancel_scan = Event()

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="scan-controls"):
            yield Input(
                str(self.initial_directory),
                placeholder="Directory",
                id="directory",
            )
            yield Input("100MB", placeholder="Minimum size", id="min-size")
            yield Button("Scan", id="scan", variant="primary")
        with Horizontal(id="view-controls"):
            yield Input(placeholder="Filter paths", id="filter")
            yield Select(
                [
                    ("Largest first", "size"),
                    ("Name", "name"),
                    ("Newest first", "modified"),
                ],
                value="size",
                allow_blank=False,
                id="sort",
            )
        yield Static(
            "Choose a directory and scan. No files are selected by default.",
            id="disk",
        )
        yield ProgressBar(total=100, show_eta=False, id="disk-bar")
        yield Static(
            "Exclusions: loaded automatically on scan and before deletion",
            id="exclusions",
        )
        yield LoadingIndicator(id="loading")
        yield DataTable(id="files", cursor_type="row", zebra_stripes=True)
        yield Static("", id="path", markup=False)
        yield Static("Selected: 0 files · 0 B", id="selected")
        yield Static("Ready", id="status", markup=False)
        with Horizontal(id="actions"):
            yield Button("Select visible", id="select-visible")
            yield Button("Delete selected", id="delete", variant="error")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns(
            "Selected", "File", "Size", "Modified (UTC)"
        )
        self.query_one("#loading").display = False

    def on_unmount(self) -> None:
        self.cancel_scan.set()

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.query_one("#loading").display = busy
        for selector in (
            "#scan",
            "#delete",
            "#select-visible",
            "#directory",
            "#min-size",
        ):
            self.query_one(selector).disabled = busy

    def action_scan(self) -> None:
        if self.busy:
            return
        try:
            minimum = parse_size(self.query_one("#min-size", Input).value)
            value = self.query_one("#directory", Input).value.strip()
            if not value:
                raise ValueError("Choose an explicit directory")
            directory = Path(value)
        except ValueError as exc:
            self.query_one("#status", Static).update(str(exc))
            return
        self.selected.clear()
        self.result = None
        self.refresh_table()
        self.cancel_scan = Event()
        self.set_busy(True)
        self.query_one("#status", Static).update("Scanning…")
        self.scan_in_background(directory, minimum)

    @work
    async def scan_in_background(self, directory: Path, minimum: int) -> None:
        try:
            self.result = await asyncio.to_thread(
                scan, directory, minimum, cancel=self.cancel_scan
            )
            disk = self.result.disk
            percentage = 100 * disk.used / disk.total if disk.total else 0
            self.query_one("#disk", Static).update(
                f"Disk: {percentage:.1f}% · {format_size(disk.used)} / "
                f"{format_size(disk.total)} · "
                f"{format_size(disk.free)} free"
            )
            self.query_one("#disk-bar", ProgressBar).update(
                progress=percentage
            )
            self.query_one("#exclusions", Static).update(
                f"Exclusions: {self.result.exclusions} configured paths; "
                "system paths and configs protected"
            )
            self.refresh_table()
            status = f"Found {len(self.result.files)} files."
            if self.result.errors:
                status += " Incomplete scan; deletion disabled. " + " | ".join(
                    self.result.errors
                )
            self.query_one("#status", Static).update(status)
        except (OSError, ValueError, UnicodeError) as exc:
            self.query_one("#status", Static).update(str(exc))
        finally:
            self.set_busy(False)

    def refresh_table(self) -> None:
        table = self.query_one(DataTable)
        table.clear()
        needle = self.query_one("#filter", Input).value.casefold()
        self.visible_files = (
            [
                file
                for file in self.result.files
                if needle in str(file.path).casefold()
            ]
            if self.result
            else []
        )
        sort = self.query_one("#sort", Select).value
        if sort == "name":
            self.visible_files.sort(key=lambda file: str(file.path).casefold())
        elif sort == "modified":
            self.visible_files.sort(
                key=lambda file: file.mtime_ns, reverse=True
            )
        for file in self.visible_files:
            modified = datetime.fromtimestamp(
                file.mtime_ns / 1e9, timezone.utc
            )
            table.add_row(
                Text("[x]" if file.path in self.selected else "[ ]"),
                Text(repr(file.path.name)),
                format_size(file.size_bytes),
                modified.strftime("%Y-%m-%d %H:%M:%S"),
                key=str(file.path),
            )
        selected_files = (
            [file for file in self.result.files if file.path in self.selected]
            if self.result
            else []
        )
        total_selected = sum(file.size_bytes for file in selected_files)
        self.query_one("#selected", Static).update(
            f"Selected: {len(selected_files)} files · "
            f"{format_size(total_selected)} logical size"
        )
        if not self.visible_files:
            self.query_one("#path", Static).update("")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self.refresh_table()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "sort":
            self.refresh_table()

    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        self.query_one("#path", Static).update(repr(event.row_key.value))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_toggle()

    def action_toggle(self) -> None:
        if self.busy or not self.visible_files:
            return
        table = self.query_one(DataTable)
        row = table.cursor_row
        if row >= len(self.visible_files):
            return
        path = self.visible_files[row].path
        if path in self.selected:
            self.selected.remove(path)
        else:
            self.selected.add(path)
        self.refresh_table()
        table.move_cursor(row=row)

    def action_select_visible(self) -> None:
        if self.busy:
            return
        paths = {file.path for file in self.visible_files}
        if paths.issubset(self.selected):
            self.selected.difference_update(paths)
        else:
            self.selected.update(paths)
        self.refresh_table()

    def action_delete(self) -> None:
        if (
            self.busy
            or self.result is None
            or self.result.errors
            or not self.selected
        ):
            return
        files = tuple(
            file for file in self.result.files if file.path in self.selected
        )
        root = self.result.directory
        self.set_busy(True)

        def finish(confirmed: bool | None) -> None:
            if confirmed:
                self.delete_in_background(root, files)
            else:
                self.set_busy(False)
                self.query_one("#status", Static).update("Deletion cancelled.")

        self.push_screen(ConfirmDelete(files), finish)

    @work
    async def delete_in_background(
        self, root: Path, files: tuple[FileRecord, ...]
    ) -> None:
        try:
            result = await asyncio.to_thread(
                clean, root, files, confirmed=True
            )
            removed = {file.path for file in result.deleted}
            if self.result:
                from dataclasses import replace

                self.result = replace(
                    self.result,
                    files=tuple(
                        file
                        for file in self.result.files
                        if file.path not in removed
                    ),
                )
            self.selected.difference_update(removed)
            self.refresh_table()
            status = (
                f"Deleted {len(result.deleted)} files · "
                f"{format_size(result.deleted_size_bytes)} logical size. "
                "Recovered disk space may differ."
            )
            if result.errors:
                status += " Errors: " + " | ".join(result.errors)
            self.query_one("#status", Static).update(status)
        except (OSError, ValueError, UnicodeError) as exc:
            self.query_one("#status", Static).update(str(exc))
        finally:
            self.set_busy(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "scan": self.action_scan,
            "delete": self.action_delete,
            "select-visible": self.action_select_visible,
        }
        action = actions.get(event.button.id or "")
        if action:
            action()
