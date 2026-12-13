"""The main application window."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QModelIndex, QPoint, QSettings, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QTableView,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..core import exporter
from ..core.formats import SUPPORTED_EXTENSIONS, file_dialog_filter
from ..core.models import Track
from .dialogs import (
    TUNEMYMUSIC_URL,
    BatchEditDialog,
    DuplicatesDialog,
    ExportDialog,
    ScanReportDialog,
    reveal_in_file_manager,
)
from .scan_worker import ScanSummary, ScanWorker
from .track_model import (
    COLUMNS,
    FILTER_ALL,
    FILTER_DUPLICATES,
    FILTER_ERRORS,
    FILTER_GUESSED,
    FILTER_MISSING_ALBUM,
    FILTER_MISSING_REQUIRED,
    TrackFilterProxy,
    TrackTableModel,
)

log = logging.getLogger(__name__)

SP = QStyle.StandardPixmap


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.resize(1260, 780)
        self.setMinimumSize(900, 520)

        self.settings = QSettings()
        self._worker: ScanWorker | None = None
        self._undo_stack: list[list[Track]] = []

        self.model = TrackTableModel(self)
        self.proxy = TrackFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()
        self._connect_signals()
        self._restore_settings()
        self._refresh_summary()
        self._update_actions()

    # ================================================================== build
    def _action(self, text: str, slot, *, icon: SP | None = None, shortcut=None, tip: str = "") -> QAction:
        action = QAction(text, self)
        if icon is not None:
            action.setIcon(self.style().standardIcon(icon))
        if shortcut is not None:
            action.setShortcut(shortcut if isinstance(shortcut, QKeySequence) else QKeySequence(shortcut))
        if tip:
            action.setStatusTip(tip)
            action.setToolTip(tip)
        action.triggered.connect(lambda _checked=False, s=slot: s())
        return action

    def _build_actions(self) -> None:
        self.act_add_files = self._action(
            "Add Files…", self.add_files, icon=SP.SP_FileIcon, shortcut=QKeySequence.StandardKey.Open,
            tip="Choose individual music files",
        )
        self.act_add_folder = self._action(
            "Add Folder…", self.add_folder, icon=SP.SP_DirOpenIcon, shortcut="Ctrl+Shift+O",
            tip="Scan a whole folder of music",
        )
        self.act_remove = self._action(
            "Remove", self.remove_selected, icon=SP.SP_TrashIcon,
            tip="Remove the selected tracks from the list (files on disk are not touched)",
        )
        shortcuts = [QKeySequence(Qt.Key.Key_Delete)]
        if sys.platform == "darwin":  # Mac keyboards label Backspace as "delete"
            shortcuts.append(QKeySequence(Qt.Key.Key_Backspace))
        self.act_remove.setShortcuts(shortcuts)

        self.act_undo = self._action(
            "Undo Remove", self.undo_remove, shortcut=QKeySequence.StandardKey.Undo,
            tip="Put back the tracks you removed last",
        )
        self.act_duplicates = self._action(
            "Duplicates…", self.find_duplicates, icon=SP.SP_FileDialogContentsView, shortcut="Ctrl+D",
            tip="Find Duplicates: review tracks that appear more than once",
        )
        self.act_batch = self._action(
            "Edit…", self.batch_edit, icon=SP.SP_FileDialogDetailedView, shortcut="Ctrl+B",
            tip="Edit Selected: set the artist, album or another field on all selected tracks",
        )
        self.act_swap = self._action(
            "Swap Title/Artist", self.swap_selected, icon=SP.SP_BrowserReload,
            tip="Fix tracks where the title and artist ended up the wrong way round",
        )
        self.act_clear = self._action("Clear List", self.clear_all, tip="Remove every track from the list")
        self.act_select_all = self._action(
            "Select All", lambda: self.table.selectAll(), shortcut=QKeySequence.StandardKey.SelectAll
        )
        self.act_export = self._action(
            "Export CSV…", self.export_csv, icon=SP.SP_DialogSaveButton, shortcut="Ctrl+E",
            tip="Save a CSV file you can upload to TuneMyMusic",
        )
        self.act_open_tmm = self._action("Open TuneMyMusic (CSV to Spotify)", self.open_tunemymusic)
        self.act_about = self._action("About", self.show_about)
        self.act_quit = self._action("Quit", self.close, shortcut=QKeySequence.StandardKey.Quit)

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        file_menu.addActions([self.act_add_files, self.act_add_folder])
        file_menu.addSeparator()
        file_menu.addAction(self.act_export)
        file_menu.addSeparator()
        file_menu.addAction(self.act_quit)

        edit_menu = bar.addMenu("&Edit")
        edit_menu.addActions([self.act_undo, self.act_select_all])
        edit_menu.addSeparator()
        edit_menu.addActions([self.act_remove, self.act_batch, self.act_swap])
        edit_menu.addSeparator()
        edit_menu.addActions([self.act_duplicates, self.act_clear])

        help_menu = bar.addMenu("&Help")
        help_menu.addAction(self.act_open_tmm)
        help_menu.addAction(self.act_about)

    def _build_toolbar(self) -> None:
        bar = QToolBar("Main")
        bar.setMovable(False)
        bar.setFloatable(False)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(bar)

        self.chk_recursive = QCheckBox("Include subfolders")
        self.chk_recursive.setChecked(True)
        self.chk_recursive.setToolTip("When adding a folder, also scan every folder inside it")
        self.chk_guess = QCheckBox("Guess from file names")
        self.chk_guess.setChecked(True)
        self.chk_guess.setToolTip(
            "When a file has no title or artist tag, try to work them out from its file name,\n"
            "e.g. “Daft Punk - One More Time.mp3”. Guessed values are shown in italics."
        )
        self.chk_folders = QCheckBox("…and folder names")
        self.chk_folders.setToolTip(
            "Also guess the artist and album from an Artist/Album/Track folder layout.\n"
            "Only helpful if your music is organised that way."
        )

        bar.addActions([self.act_add_files, self.act_add_folder])
        bar.addSeparator()
        bar.addActions([self.act_remove, self.act_duplicates, self.act_batch, self.act_swap])

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)
        bar.addAction(self.act_export)
        export_button = bar.widgetForAction(self.act_export)
        if export_button is not None:
            export_button.setObjectName("exportButton")
        self.toolbar = bar

    def _build_central(self) -> None:
        # --- filter row
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search title, artist, album or file path…")
        self.search.setClearButtonEnabled(True)
        self.filter_combo = QComboBox()
        for label, mode in (
            ("All tracks", FILTER_ALL),
            ("Missing title or artist", FILTER_MISSING_REQUIRED),
            ("Missing album", FILTER_MISSING_ALBUM),
            ("Guessed from file names", FILTER_GUESSED),
            ("Duplicates", FILTER_DUPLICATES),
            ("Unreadable files", FILTER_ERRORS),
        ):
            self.filter_combo.addItem(label, mode)
        self.summary_label = QLabel()
        self.summary_label.setTextFormat(Qt.TextFormat.RichText)
        self.summary_label.setObjectName("muted")

        options_row = QHBoxLayout()
        options_row.setSpacing(18)
        options_label = QLabel("When adding music:")
        options_label.setObjectName("muted")
        options_row.addWidget(options_label)
        options_row.addWidget(self.chk_recursive)
        options_row.addWidget(self.chk_guess)
        options_row.addWidget(self.chk_folders)
        options_row.addStretch(1)

        filter_row = QHBoxLayout()
        filter_row.addWidget(self.search, 1)
        filter_row.addWidget(QLabel("Show:"))
        filter_row.addWidget(self.filter_combo)
        filter_row.addSpacing(8)
        filter_row.addWidget(self.summary_label)

        # --- table
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.horizontalHeader().setSectionsMovable(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        for i, column in enumerate(COLUMNS):
            self.table.setColumnWidth(i, column.width)
            self.table.setColumnHidden(i, not column.visible)

        # --- empty state
        self.empty_page = self._build_empty_page()

        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty_page)
        self.stack.addWidget(self.table)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 4, 12, 8)
        layout.setSpacing(8)
        layout.addLayout(options_row)
        layout.addLayout(filter_row)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(body)

    def _build_empty_page(self) -> QWidget:
        card = QFrame()
        card.setObjectName("dropCard")
        card.setMaximumWidth(620)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(40, 36, 40, 36)
        inner.setSpacing(12)

        title = QLabel("Add your music")
        title.setObjectName("emptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel("Drag files or folders here, or choose them with the buttons below.")
        subtitle.setObjectName("emptySubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)

        folder_btn = QPushButton("Add Folder…")
        folder_btn.setObjectName("primaryButton")
        folder_btn.clicked.connect(self.add_folder)
        files_btn = QPushButton("Add Files…")
        files_btn.clicked.connect(self.add_files)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(folder_btn)
        buttons.addWidget(files_btn)
        buttons.addStretch(1)

        formats = ", ".join(sorted(e.lstrip(".").upper() for e in SUPPORTED_EXTENSIONS))
        note = QLabel(
            f"Supported: {formats}\n"
            "Your files are only read on this computer. Nothing is uploaded."
        )
        note.setObjectName("muted")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setWordWrap(True)

        inner.addWidget(title)
        inner.addWidget(subtitle)
        inner.addSpacing(6)
        inner.addLayout(buttons)
        inner.addSpacing(6)
        inner.addWidget(note)

        page = QWidget()
        outer = QHBoxLayout(page)
        outer.addStretch(1)
        outer.addWidget(card, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addStretch(1)
        return page

    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.progress_label = QLabel()
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setTextVisible(False)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel_scan)
        for widget in (self.progress_label, self.progress_bar, self.cancel_button):
            widget.hide()
            bar.addPermanentWidget(widget)

    def _connect_signals(self) -> None:
        self._summary_timer = QTimer(self)
        self._summary_timer.setSingleShot(True)
        self._summary_timer.setInterval(150)
        self._summary_timer.timeout.connect(self._refresh_summary)
        self.model.changed.connect(self._summary_timer.start)
        # Switching between the empty state and the table should feel instant.
        for signal in (self.model.rowsInserted, self.model.rowsRemoved, self.model.modelReset):
            signal.connect(lambda *_: self._update_page())

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(lambda: self.proxy.set_search_text(self.search.text()))
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.filter_combo.currentIndexChanged.connect(
            lambda _i: self.proxy.set_mode(self.filter_combo.currentData())
        )

        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())
        self.table.customContextMenuRequested.connect(self._show_row_menu)
        self.table.horizontalHeader().customContextMenuRequested.connect(self._show_header_menu)
        self.chk_guess.toggled.connect(self.chk_folders.setEnabled)

    # ================================================================ settings
    def _restore_settings(self) -> None:
        s = self.settings
        geometry = s.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        self.chk_recursive.setChecked(s.value("scan/recursive", True, type=bool))
        self.chk_guess.setChecked(s.value("scan/guess", True, type=bool))
        self.chk_folders.setChecked(s.value("scan/folders", False, type=bool))
        self.chk_folders.setEnabled(self.chk_guess.isChecked())
        hidden = s.value("table/hidden_columns")
        if hidden is not None:
            hidden_keys = set(hidden if isinstance(hidden, list) else [hidden])
            for i, column in enumerate(COLUMNS):
                self.table.setColumnHidden(i, column.key in hidden_keys)

    def _save_settings(self) -> None:
        s = self.settings
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("scan/recursive", self.chk_recursive.isChecked())
        s.setValue("scan/guess", self.chk_guess.isChecked())
        s.setValue("scan/folders", self.chk_folders.isChecked())
        hidden = [c.key for i, c in enumerate(COLUMNS) if self.table.isColumnHidden(i)]
        s.setValue("table/hidden_columns", hidden or [""])

    # ================================================================= adding
    def _start_dir(self) -> str:
        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation) or str(Path.home())
        saved = str(self.settings.value("scan/last_dir", default))
        return saved if os.path.isdir(saved) else default

    def add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose music files", self._start_dir(), file_dialog_filter())
        if paths:
            self.settings.setValue("scan/last_dir", os.path.dirname(paths[0]))
            self.start_scan(paths)

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a music folder", self._start_dir())
        if folder:
            self.settings.setValue("scan/last_dir", os.path.dirname(folder.rstrip("/\\")) or folder)
            self.start_scan([folder])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.start_scan(paths)

    # ================================================================ scanning
    def start_scan(self, paths: list[str]) -> None:
        """Scan files and/or folders in the background and add what is found."""
        if self._worker is not None:
            self.statusBar().showMessage("A scan is already running. Wait for it to finish or cancel it.", 5000)
            return
        paths = [p for p in paths if p]
        if not paths:
            return
        worker = ScanWorker(
            paths,
            recursive=self.chk_recursive.isChecked(),
            guess_missing_info=self.chk_guess.isChecked(),
            use_folders=self.chk_guess.isChecked() and self.chk_folders.isChecked(),
            known_paths=self.model.known_paths(),
            parent=self,
        )
        worker.discovery_progress.connect(self._on_discovery_progress)
        worker.progress.connect(self._on_progress)
        worker.batch_ready.connect(self.model.add_tracks)
        worker.scan_finished.connect(self._on_scan_finished)
        self._worker = worker
        self._set_scanning(True)
        self.progress_label.setText("Looking for music files…")
        self.progress_bar.setRange(0, 0)  # busy indicator until we know the total
        worker.start()

    def cancel_scan(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.progress_label.setText("Cancelling…")
            self.cancel_button.setEnabled(False)

    def _set_scanning(self, scanning: bool) -> None:
        for widget in (self.progress_label, self.progress_bar, self.cancel_button):
            widget.setVisible(scanning)
        self.cancel_button.setEnabled(scanning)
        for action in (self.act_add_files, self.act_add_folder):
            action.setEnabled(not scanning)
        self._update_actions()

    def _on_discovery_progress(self, found: int) -> None:
        self.progress_label.setText(f"Looking for music files… {found:,} found")

    def _on_progress(self, done: int, total: int) -> None:
        if total <= 0:
            return
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(done)
        self.progress_label.setText(f"Reading tags… {done:,} / {total:,}")

    def _on_scan_finished(self, summary: ScanSummary) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.wait()
            worker.deleteLater()
        self._set_scanning(False)
        self.model.refresh_all()  # earlier rows may now be duplicates of newly added ones

        parts = [f"Added {summary.added:,} track{'s' if summary.added != 1 else ''}"]
        if summary.already_loaded:
            parts.append(f"{summary.already_loaded:,} already in the list")
        if summary.unreadable:
            parts.append(f"{len(summary.unreadable):,} with unreadable tags (see Status column)")
        if summary.cancelled:
            parts.append("cancelled")
        if summary.fatal:
            parts.append("stopped by an error")
        if summary.added == 0 and not summary.cancelled and not summary.has_report:
            parts = ["No new music files found"]
        self.statusBar().showMessage(" · ".join(parts), 10000)

        if summary.has_report:
            self._show_scan_report(summary)

    def _show_scan_report(self, summary: ScanSummary) -> None:
        lines: list[str] = []
        if summary.fatal:
            lines.append(f"The scan stopped unexpectedly: {summary.fatal}")
            lines.append("")
        if summary.unsupported:
            lines.append(f"Unsupported file type ({len(summary.unsupported)}):")
            lines.extend(f"  {p}" for p in summary.unsupported[:200])
            lines.append("")
        if summary.problems:
            lines.append(f"Folders or files that could not be opened ({len(summary.problems)}):")
            lines.extend(f"  {p}" for p in summary.problems[:200])
        ScanReportDialog(lines, self).exec()

    # ================================================================= editing
    def _selected_rows(self) -> list[int]:
        rows = {self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        return sorted(r for r in rows if r >= 0)

    def remove_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        removed = self.model.remove_rows(rows)
        if removed:
            self._undo_stack.append(removed)
            n = len(removed)
            self.statusBar().showMessage(f"Removed {n:,} track{'s' if n != 1 else ''}. Edit › Undo Remove brings them back.", 8000)
        self._update_actions()

    def undo_remove(self) -> None:
        if not self._undo_stack:
            return
        tracks = self._undo_stack.pop()
        self.model.add_tracks(tracks)
        self.model.refresh_all()
        self.statusBar().showMessage(f"Restored {len(tracks):,} track{'s' if len(tracks) != 1 else ''}", 5000)
        self._update_actions()

    def clear_all(self) -> None:
        count = self.model.rowCount()
        if not count:
            return
        answer = QMessageBox.question(
            self,
            "Clear list?",
            f"Remove all {count:,} tracks from the list? Your music files are not affected.\n"
            "You can bring them back with Undo Remove.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            removed = self.model.clear()
            if removed:
                self._undo_stack.append(removed)
            self._update_actions()

    def swap_selected(self) -> None:
        rows = self._selected_rows()
        if rows:
            n = self.model.swap_title_artist(rows)
            self.statusBar().showMessage(f"Swapped title and artist on {n:,} track{'s' if n != 1 else ''}", 5000)

    def batch_edit(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        dialog = BatchEditDialog(len(rows), self)
        if dialog.exec():
            key, value, only_empty = dialog.values()
            n = self.model.set_field(rows, key, value, only_if_empty=only_empty)
            self.statusBar().showMessage(f"Updated {n:,} track{'s' if n != 1 else ''}", 5000)

    def find_duplicates(self) -> None:
        if self.model.stats().duplicate_copies == 0:
            QMessageBox.information(
                self, "No duplicates", "No duplicate tracks were found.\n\n"
                "Tracks count as duplicates when they have the same title and artist."
            )
            return
        dialog = DuplicatesDialog(self.model.tracks(), self)
        if dialog.exec():
            doomed = dialog.tracks_to_remove()
            removed = self.model.remove_tracks(doomed)
            if removed:
                self._undo_stack.append(removed)
                self.statusBar().showMessage(
                    f"Removed {len(removed):,} duplicate{'s' if len(removed) != 1 else ''}. Edit › Undo Remove brings them back.", 8000
                )
            self._update_actions()

    # ================================================================== export
    def export_csv(self) -> None:
        tracks = self.model.tracks()
        if not tracks:
            QMessageBox.information(self, "Nothing to export", "Add some music first.")
            return
        dialog = ExportDialog(tracks, self.settings, self)
        if not dialog.exec():
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = exporter.export_csv(tracks, dialog.destination(), dialog.options())
        except exporter.ExportError as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        except Exception as exc:  # unexpected: show it rather than crash
            QApplication.restoreOverrideCursor()
            log.exception("Export failed")
            QMessageBox.critical(self, "Export failed", f"Something unexpected went wrong:\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        self._show_export_success(result)

    def _show_export_success(self, result: exporter.ExportResult) -> None:
        n_files = len(result.files)
        lines = [f"Exported {result.tracks_written:,} track{'s' if result.tracks_written != 1 else ''}"
                 + (f" into {n_files} files." if n_files > 1 else ".")]
        if result.skipped_incomplete:
            lines.append(f"{result.skipped_incomplete:,} skipped (missing title or artist).")
        if result.skipped_duplicates:
            lines.append(f"{result.skipped_duplicates:,} skipped (duplicates).")
        lines.append("")
        lines.extend(str(p) for p in result.files[:5])
        if n_files > 5:
            lines.append(f"…and {n_files - 5} more")

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Export complete")
        box.setText("\n".join(lines))
        box.setInformativeText(
            "Next, go to TuneMyMusic, choose “Upload file” as the source, and pick this CSV. "
            "Choose Spotify as the destination."
        )
        open_site = box.addButton("Open TuneMyMusic", QMessageBox.ButtonRole.ActionRole)
        show_folder = box.addButton("Show in Folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        clicked = box.clickedButton()
        if clicked is open_site:
            self.open_tunemymusic()
        elif clicked is show_folder:
            reveal_in_file_manager(str(result.files[0]))

    def open_tunemymusic(self) -> None:
        QDesktopServices.openUrl(QUrl(TUNEMYMUSIC_URL))

    # ============================================================ menus & misc
    def _show_row_menu(self, pos: QPoint) -> None:
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        if not self.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.table.selectRow(index.row())
        menu = QMenu(self)
        menu.addActions([self.act_remove, self.act_batch, self.act_swap])
        menu.addSeparator()
        reveal = menu.addAction("Show File in Folder")
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is reveal:
            track = self.model.track_at(self.proxy.mapToSource(index).row())
            reveal_in_file_manager(track.path)

    def _show_header_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        header = self.table.horizontalHeader()
        for i, column in enumerate(COLUMNS):
            action = menu.addAction(column.title if column.key != "track_number" else "Track number")
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(i))
            action.toggled.connect(lambda shown, col=i: self.table.setColumnHidden(col, not shown))
        menu.exec(header.mapToGlobal(pos))

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>Scans your local music files and creates a CSV that you can upload to "
            f"<a href='{TUNEMYMUSIC_URL}'>TuneMyMusic</a> to import your music into Spotify.</p>"
            "<p>Tags are read with <a href='https://mutagen.readthedocs.io'>Mutagen</a>. "
            "Your files are only read locally and are never modified.</p>"
            "<p style='color:gray'>This is an independent tool and is not affiliated with "
            "TuneMyMusic or Spotify.</p>",
        )

    def _update_page(self) -> None:
        self.stack.setCurrentWidget(self.table if self.model.rowCount() else self.empty_page)

    def _refresh_summary(self) -> None:
        stats = self.model.stats()
        self._update_page()
        if not stats.total:
            self.summary_label.setText("")
        else:
            bits = [f"<b>{stats.total:,}</b> tracks"]
            if stats.missing_required:
                bits.append(f"<span style='color:#d97706'><b>{stats.missing_required:,}</b> missing title/artist</span>")
            if stats.duplicate_copies:
                bits.append(f"<span style='color:#6366f1'><b>{stats.duplicate_copies:,}</b> duplicate copies</span>")
            if stats.guessed:
                bits.append(f"{stats.guessed:,} guessed")
            self.summary_label.setText(" · ".join(bits))
        self._update_actions()

    def _update_actions(self) -> None:
        has_rows = self.model.rowCount() > 0
        has_selection = self.table.selectionModel().hasSelection() if self.table else False
        scanning = self._worker is not None
        self.act_remove.setEnabled(has_selection)
        self.act_batch.setEnabled(has_selection)
        self.act_swap.setEnabled(has_selection)
        self.act_duplicates.setEnabled(has_rows and not scanning)
        self.act_export.setEnabled(has_rows and not scanning)
        self.act_clear.setEnabled(has_rows and not scanning)
        self.act_select_all.setEnabled(has_rows)
        self.act_undo.setEnabled(bool(self._undo_stack) and not scanning)

    def closeEvent(self, event) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self._worker.wait(5000)
        self._save_settings()
        super().closeEvent(event)
