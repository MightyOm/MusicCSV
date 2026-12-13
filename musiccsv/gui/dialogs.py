"""Dialog windows: export options, duplicate review, batch edit, scan report."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.duplicates import (
    STRATEGY_FIRST,
    STRATEGY_NONE,
    STRATEGY_QUALITY,
    find_duplicate_groups,
    pick_keeper,
)
from ..core.exporter import (
    DEFAULT_PLAYLIST_NAME,
    MODE_FAVORITES,
    MODE_PLAYLIST,
    ExportOptions,
    plan_export,
)
from ..core.models import Track, describe_quality, format_duration

TUNEMYMUSIC_URL = "https://www.tunemymusic.com/transfer/csv-to-spotify"


def _default_export_dir() -> str:
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())


# ===================================================================== export
class ExportDialog(QDialog):
    """Choose where to save the CSV and how to label it."""

    def __init__(self, tracks: Sequence[Track], settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export CSV for TuneMyMusic")
        self.setMinimumWidth(600)
        self._tracks = tracks
        self._settings = settings

        # --- destination
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Where should the CSV file be saved?")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)

        last_dir = str(settings.value("export/dir", _default_export_dir()))
        self.path_edit.setText(str(Path(last_dir) / "my-music-library.csv"))

        # --- what to import as
        self.rb_playlist = QRadioButton("A playlist named:")
        self.rb_favorites = QRadioButton("My favorite songs (Spotify “Liked Songs”)")
        self.name_edit = QLineEdit(str(settings.value("export/playlist_name", DEFAULT_PLAYLIST_NAME)))
        self.name_edit.setPlaceholderText(DEFAULT_PLAYLIST_NAME)
        favorites = settings.value("export/mode", MODE_PLAYLIST) == MODE_FAVORITES
        self.rb_favorites.setChecked(favorites)
        self.rb_playlist.setChecked(not favorites)
        self.name_edit.setEnabled(not favorites)
        self.rb_playlist.toggled.connect(self.name_edit.setEnabled)

        mode_box = QGroupBox("Import into Spotify as")
        mode_layout = QVBoxLayout(mode_box)
        name_row = QHBoxLayout()
        name_row.addWidget(self.rb_playlist)
        name_row.addWidget(self.name_edit, 1)
        mode_layout.addLayout(name_row)
        mode_layout.addWidget(self.rb_favorites)

        # --- clean-up options
        self.chk_incomplete = QCheckBox("Skip tracks that have no title or no artist")
        self.chk_dups = QCheckBox("Skip duplicates (same title and artist)")
        self.chk_incomplete.setChecked(settings.value("export/skip_incomplete", True, type=bool))
        self.chk_dups.setChecked(settings.value("export/skip_duplicates", True, type=bool))

        self.split_spin = QSpinBox()
        self.split_spin.setRange(0, 1_000_000)
        self.split_spin.setSpecialValueText("Don’t split")
        self.split_spin.setSuffix(" tracks per file")
        self.split_spin.setValue(settings.value("export/split", 0, type=int))
        self.split_spin.setToolTip(
            "Large libraries can be cut into several smaller CSV files that you upload one at a time."
        )

        self.chk_bom = QCheckBox("Add a UTF-8 byte-order mark (only if Excel shows garbled accents)")
        self.chk_bom.setChecked(settings.value("export/bom", False, type=bool))

        options_box = QGroupBox("Clean-up")
        form = QFormLayout(options_box)
        form.addRow(self.chk_incomplete)
        form.addRow(self.chk_dups)
        form.addRow("Split into files of:", self.split_spin)
        form.addRow(self.chk_bom)

        # --- summary + next steps
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        hint = QLabel(
            "<b>Next:</b> open <a href='" + TUNEMYMUSIC_URL + "'>tunemymusic.com</a>, choose "
            "<i>Upload file</i> as the source, pick this CSV, then choose Spotify as the destination."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        hint.setOpenExternalLinks(True)

        # --- buttons
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.export_button = QPushButton("Export CSV")
        self.export_button.setObjectName("primaryButton")
        self.export_button.setDefault(True)
        buttons.addButton(self.export_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Save to:"))
        layout.addLayout(path_row)
        layout.addWidget(mode_box)
        layout.addWidget(options_box)
        layout.addWidget(self.summary)
        layout.addWidget(hint)
        layout.addWidget(buttons)

        for widget in (self.chk_incomplete, self.chk_dups):
            widget.toggled.connect(self._update_summary)
        self.path_edit.textChanged.connect(self._update_summary)
        self._update_summary()

    # ------------------------------------------------------------------ logic
    def options(self) -> ExportOptions:
        return ExportOptions(
            mode=MODE_FAVORITES if self.rb_favorites.isChecked() else MODE_PLAYLIST,
            playlist_name=self.name_edit.text().strip() or DEFAULT_PLAYLIST_NAME,
            skip_incomplete=self.chk_incomplete.isChecked(),
            skip_duplicates=self.chk_dups.isChecked(),
            max_tracks_per_file=self.split_spin.value(),
            utf8_bom=self.chk_bom.isChecked(),
        )

    def destination(self) -> str:
        path = self.path_edit.text().strip()
        if path and not path.lower().endswith(".csv"):
            path += ".csv"
        return path

    def _update_summary(self) -> None:
        plan = plan_export(self._tracks, self.options())
        lines = [f"<b>{plan.count:,}</b> track{'s' if plan.count != 1 else ''} will be exported."]
        if plan.skipped_incomplete:
            lines.append(f"{len(plan.skipped_incomplete):,} skipped for missing title or artist.")
        if plan.skipped_duplicates:
            lines.append(f"{len(plan.skipped_duplicates):,} skipped as duplicates.")
        if not self.chk_incomplete.isChecked():
            missing = sum(1 for t in self._tracks if not t.has_required_fields)
            if missing:
                lines.append(
                    f"<span style='color:#d97706'>{missing:,} track{'s' if missing != 1 else ''} without a title "
                    "or artist will be included and probably won’t be matched.</span>"
                )
        self.summary.setText("<br>".join(lines))
        self.export_button.setEnabled(plan.count > 0 and bool(self.path_edit.text().strip()))

    def _browse(self) -> None:
        start = self.path_edit.text().strip() or str(Path(_default_export_dir()) / "my-music-library.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save CSV file", start, "CSV files (*.csv)")
        if path:
            self.path_edit.setText(path)

    def accept(self) -> None:
        destination = Path(self.destination())
        if not destination.parent.is_dir():
            QMessageBox.warning(self, "Folder not found", f"The folder “{destination.parent}” does not exist.")
            return
        if destination.exists():
            answer = QMessageBox.question(
                self,
                "Replace file?",
                f"“{destination.name}” already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        opts = self.options()
        s = self._settings
        s.setValue("export/dir", str(destination.parent))
        s.setValue("export/mode", opts.mode)
        s.setValue("export/playlist_name", opts.playlist_name)
        s.setValue("export/skip_incomplete", opts.skip_incomplete)
        s.setValue("export/skip_duplicates", opts.skip_duplicates)
        s.setValue("export/split", opts.max_tracks_per_file)
        s.setValue("export/bom", opts.utf8_bom)
        super().accept()


# ================================================================= duplicates
class DuplicatesDialog(QDialog):
    """Review groups of duplicate tracks and tick the copies to remove."""

    _UID_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self, tracks: Sequence[Track], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find duplicates")
        self.resize(900, 600)
        self._tracks = tracks
        self._by_uid: dict[int, Track] = {}
        self._groups: list[list[Track]] = []

        intro = QLabel(
            "Tracks with the same title and artist are grouped below. "
            "<b>Ticked tracks will be removed</b> from the table (your files on disk are never touched)."
        )
        intro.setWordWrap(True)

        self.combo = QComboBox()
        self.combo.addItem("Keep the best quality copy", STRATEGY_QUALITY)
        self.combo.addItem("Keep the first copy found", STRATEGY_FIRST)
        self.combo.addItem("Don’t pre-select anything", STRATEGY_NONE)
        self.combo.currentIndexChanged.connect(self._apply_strategy)

        self.chk_album = QCheckBox("Album must match too")
        self.chk_album.setToolTip("Treat the same song on two different albums as different tracks.")
        self.chk_album.toggled.connect(self._rebuild)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Pre-select:"))
        controls.addWidget(self.combo)
        controls.addSpacing(16)
        controls.addWidget(self.chk_album)
        controls.addStretch(1)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Track / album", "Quality", "Length", "File"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(0, 320)
        header.resizeSection(1, 130)
        header.resizeSection(2, 70)
        header.setStretchLastSection(True)
        self.tree.itemChanged.connect(self._update_summary)

        self.summary = QLabel()
        self.remove_button = QPushButton("Remove ticked tracks")
        self.remove_button.setObjectName("primaryButton")
        self.remove_button.setDefault(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton(self.remove_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        bottom = QHBoxLayout()
        bottom.addWidget(self.summary, 1)
        bottom.addWidget(buttons)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(controls)
        layout.addWidget(self.tree, 1)
        layout.addLayout(bottom)

        self._rebuild()

    def _rebuild(self) -> None:
        self._groups = find_duplicate_groups(self._tracks, include_album=self.chk_album.isChecked())
        self._by_uid = {t.uid: t for group in self._groups for t in group}
        self.tree.blockSignals(True)
        self.tree.clear()
        for group in self._groups:
            head = group[0]
            parent = QTreeWidgetItem([f"{head.title} — {head.artist}", f"{len(group)} copies", "", ""])
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            self.tree.addTopLevelItem(parent)
            for track in group:
                child = QTreeWidgetItem(
                    [
                        track.album or "(no album)",
                        describe_quality(track),
                        format_duration(track.duration),
                        track.path,
                    ]
                )
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(0, Qt.CheckState.Unchecked)
                child.setData(0, self._UID_ROLE, track.uid)
                child.setToolTip(3, track.path)
                parent.addChild(child)
        if len(self._groups) <= 300:
            self.tree.expandAll()
        self.tree.blockSignals(False)
        self._apply_strategy()

    def _apply_strategy(self) -> None:
        strategy = self.combo.currentData()
        keepers = {id(g): pick_keeper(g, strategy) for g in self._groups}
        self.tree.blockSignals(True)
        for i, group in enumerate(self._groups):
            parent = self.tree.topLevelItem(i)
            keeper = keepers[id(group)]
            for j, track in enumerate(group):
                remove = keeper is not None and track is not keeper
                parent.child(j).setCheckState(0, Qt.CheckState.Checked if remove else Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._update_summary()

    def _iter_children(self):
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            yield parent, [parent.child(j) for j in range(parent.childCount())]

    def tracks_to_remove(self) -> list[Track]:
        result = []
        for _, children in self._iter_children():
            for child in children:
                if child.checkState(0) == Qt.CheckState.Checked:
                    result.append(self._by_uid[child.data(0, self._UID_ROLE)])
        return result

    def _fully_ticked_groups(self) -> int:
        return sum(
            1
            for _, children in self._iter_children()
            if children and all(c.checkState(0) == Qt.CheckState.Checked for c in children)
        )

    def _update_summary(self, *_args) -> None:
        marked = len(self.tracks_to_remove())
        text = f"{len(self._groups):,} duplicate group{'s' if len(self._groups) != 1 else ''} · {marked:,} track{'s' if marked != 1 else ''} ticked for removal"
        wiped = self._fully_ticked_groups()
        if wiped:
            text += f" · <span style='color:#d97706'>{wiped} group{'s' if wiped != 1 else ''} fully ticked</span>"
        self.summary.setText(text)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.remove_button.setEnabled(marked > 0)

    def accept(self) -> None:
        wiped = self._fully_ticked_groups()
        if wiped:
            answer = QMessageBox.question(
                self,
                "Remove every copy?",
                f"{wiped} group{'s have' if wiped != 1 else ' has'} all copies ticked, so those songs will "
                "disappear from the table completely. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().accept()


# ================================================================== batch edit
class BatchEditDialog(QDialog):
    """Set one field on all selected tracks."""

    FIELDS = (
        ("artist", "Artist"),
        ("album", "Album"),
        ("album_artist", "Album artist"),
        ("genre", "Genre"),
        ("year", "Year"),
        ("title", "Title"),
    )

    def __init__(self, count: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit selected tracks")
        self.setMinimumWidth(420)
        self.field_combo = QComboBox()
        for key, label in self.FIELDS:
            self.field_combo.addItem(label, key)
        self.value_edit = QLineEdit()
        self.value_edit.setPlaceholderText("New value (leave empty to clear the field)")
        self.only_empty = QCheckBox("Only fill in tracks where this field is empty")

        form = QFormLayout()
        form.addRow("Set field:", self.field_combo)
        form.addRow("To:", self.value_edit)
        form.addRow(self.only_empty)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        apply = QPushButton(f"Apply to {count:,} track{'s' if count != 1 else ''}")
        apply.setObjectName("primaryButton")
        apply.setDefault(True)
        buttons.addButton(apply, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str, bool]:
        return self.field_combo.currentData(), self.value_edit.text(), self.only_empty.isChecked()


# ================================================================ scan report
class ScanReportDialog(QDialog):
    """Lists anything the scan could not handle."""

    def __init__(self, lines: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Scan report")
        self.resize(720, 420)
        label = QLabel("Some items could not be added. Everything else was scanned normally.")
        label.setWordWrap(True)
        self.text = QPlainTextEdit("\n".join(lines))
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        copy = QPushButton("Copy to clipboard")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.text.toPlainText()))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(copy)
        row.addStretch(1)
        row.addWidget(buttons)

        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self.text, 1)
        layout.addLayout(row)


def reveal_in_file_manager(path: str) -> None:
    """Open the system file manager with *path* selected (where the OS supports it)."""
    import subprocess
    import sys

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    try:
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path) or "."))
    except OSError:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path) or "."))
