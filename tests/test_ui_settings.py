from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def test_settings_pages_persist_and_describe_categories(qapp, tmp_path):
    from ui.context import build_context
    from ui.settings_window import CATEGORY_META, SettingsWindow

    ctx = build_context(tmp_path / "settings.db")
    window = SettingsWindow(ctx)
    try:
        assert window.current_description.text() == CATEGORY_META["general"][1]
        assert window.general_page.context_spin.value() == 60_000

        window.general_page.context_spin.setValue(72_000)
        window.general_page.auto_scan_check.setChecked(False)
        window.general_page.save()
        assert ctx.db.get_setting("context_chars") == "72000"
        assert ctx.db.get_setting("auto_scan") == "false"

        window.show_category("advanced")
        assert window.current_crumb.text() == "Advanced"
        assert window.current_description.text() == CATEGORY_META["advanced"][1]
        window.advanced_page.ignored_dirs_edit.setText("tmp, coverage")
        window.advanced_page.test_timeout_spin.setValue(120)
        window.advanced_page.save()
        assert ctx.db.get_setting("ignored_dirs") == "tmp, coverage"
        assert ctx.db.get_setting("test_timeout") == "120"

        window.show_category("storage")
        assert str(tmp_path) in window.storage_page.folder_label.text()
        assert "schema" in window.storage_page.database_label.text()

        window.show_category("about")
        assert "Python" in window.about_page.runtime_label.text()
        assert "providers enabled" in window.about_page.workspace_label.text()

        window.search.setText("timeout")
        labels = [
            window.nav.item(row).text()
            for row in range(window.nav.count())
            if window.nav.item(row).data(0x0100) not in ("header", None)
        ]
        assert "Advanced" in labels
    finally:
        window.close()


def test_settings_search_filters_without_breaking_navigation(qapp, tmp_path):
    from ui.context import build_context
    from ui.settings_window import SettingsWindow

    ctx = build_context(tmp_path / "search.db")
    window = SettingsWindow(ctx)
    try:
        window.search.setText("zzzz-no-setting")
        assert window.nav.count() == 1
        window.search.clear()
        window.show_category("appearance")
        assert window.stack.currentWidget() is window.scrolls["appearance"]
        appearance = window.appearance_page
        assert appearance.theme_combo.count() == 2
        appearance.font_spin.setValue(11)
        appearance.apply()
        assert ctx.db.get_setting("font_size") == "11"
        appearance.font_spin.setValue(10)
        appearance.apply()
        assert ctx.db.get_setting("font_size") == "10"
    finally:
        window.close()
