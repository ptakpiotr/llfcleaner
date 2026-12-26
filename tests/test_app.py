from pathlib import Path
from typing import Callable

from textual.widgets import DataTable, Input

from llfcleaner.app import CleanerApp, ConfirmDelete


async def test_scan_filter_selection_and_cancel(
    make_file: Callable[[str, int], Path],
) -> None:
    file = make_file("visible", 20)
    secret = make_file("secret", 30)
    (file.parent / ".llfcleanercfg").write_text("secret\n", encoding="utf-8")
    app = CleanerApp(file.parent)
    async with app.run_test(size=(110, 40)) as pilot:
        app.query_one("#min-size", Input).value = "1B"
        app.action_scan()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.query_one(DataTable).row_count == 1
        assert app.result and [record.path for record in app.result.files] == [
            file
        ]
        app.query_one("#files").focus()
        await pilot.press("space")
        assert app.selected == {file}
        app.action_delete()
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDelete)
        assert app.focused and app.focused.id == "cancel"
        await pilot.click("#cancel")
        await pilot.pause()
        assert file.exists() and secret.exists() and not app.busy
        app.query_one("#filter", Input).value = "no-match"
        await pilot.pause()
        assert app.query_one(DataTable).row_count == 0


async def test_confirm_deletes_only_displayed_snapshot(
    make_file: Callable[[str, int], Path],
) -> None:
    file = make_file("approved", 20)
    app = CleanerApp(file.parent)
    async with app.run_test(size=(110, 40)) as pilot:
        app.query_one("#min-size", Input).value = "1"
        app.action_scan()
        await app.workers.wait_for_complete()
        app.action_select_visible()
        app.action_delete()
        await pilot.pause()
        new = make_file("new", 40)
        await pilot.click("#confirm-delete")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert not file.exists() and new.exists()
        assert not app.selected


async def test_changed_rules_after_modal_prevent_deletion(
    make_file: Callable[[str, int], Path],
) -> None:
    file = make_file("file", 20)
    app = CleanerApp(file.parent)
    async with app.run_test(size=(110, 40)) as pilot:
        app.query_one("#min-size", Input).value = "1"
        app.action_scan()
        await app.workers.wait_for_complete()
        app.action_select_visible()
        app.action_delete()
        await pilot.pause()
        (file.parent / ".llfcleanercfg").write_text("file\n", encoding="utf-8")
        await pilot.click("#confirm-delete")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert file.exists() and not app.busy
