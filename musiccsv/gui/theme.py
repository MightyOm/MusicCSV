"""Look and feel: one stylesheet that adapts to light and dark system themes."""

ACCENT = "#5b6cff"
ACCENT_HOVER = "#4b5df0"


def stylesheet() -> str:
    """Qt stylesheet. Colours come from the active palette wherever possible,
    so the app follows the operating system's light or dark mode."""
    return f"""
    QToolBar {{ border: none; padding: 6px 8px; spacing: 4px; }}
    QToolBar QToolButton {{
        padding: 6px 10px; border-radius: 6px; border: 1px solid transparent;
    }}
    QToolBar QToolButton:hover {{ background-color: palette(midlight); border-color: palette(mid); }}
    QToolBar QToolButton:pressed {{ background-color: palette(mid); }}
    QToolBar QToolButton:disabled {{ color: palette(placeholder-text); }}
    QToolBar QToolButton#exportButton {{
        background-color: {ACCENT}; color: white; font-weight: 600; padding: 6px 16px;
    }}
    QToolBar QToolButton#exportButton:hover {{ background-color: {ACCENT_HOVER}; }}
    QToolBar QToolButton#exportButton:disabled {{
        background-color: palette(midlight); color: palette(placeholder-text);
    }}
    QToolBar QCheckBox {{ padding: 0 6px; }}
    QToolBar::separator {{ width: 1px; background: palette(mid); margin: 4px 8px; }}

    QLineEdit, QComboBox {{
        padding: 5px 8px; border: 1px solid palette(mid); border-radius: 6px; background: palette(base);
    }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}

    QTableView, QTreeWidget {{
        border: 1px solid palette(mid); border-radius: 6px;
        alternate-background-color: palette(alternate-base);
        selection-background-color: {ACCENT}; selection-color: white;
    }}
    QTableView::item {{ padding: 0 6px; }}
    QHeaderView::section {{
        padding: 6px 8px; border: none; border-bottom: 1px solid palette(mid);
        border-right: 1px solid palette(midlight); background: palette(window); font-weight: 600;
    }}

    QPushButton {{
        padding: 6px 16px; border: 1px solid palette(mid); border-radius: 6px; background: palette(button);
    }}
    QPushButton:hover {{ border-color: {ACCENT}; }}
    QPushButton:disabled {{ color: palette(placeholder-text); }}
    QPushButton#primaryButton {{
        background-color: {ACCENT}; color: white; border-color: {ACCENT}; font-weight: 600;
    }}
    QPushButton#primaryButton:hover {{ background-color: {ACCENT_HOVER}; }}
    QPushButton#primaryButton:disabled {{
        background-color: palette(midlight); color: palette(placeholder-text); border-color: palette(mid);
    }}

    QProgressBar {{
        border: 1px solid palette(mid); border-radius: 4px; text-align: center; min-height: 14px; max-height: 14px;
    }}
    QProgressBar::chunk {{ background-color: {ACCENT}; border-radius: 3px; }}

    QLabel#emptyTitle {{ font-size: 24px; font-weight: 700; }}
    QLabel#emptySubtitle {{ font-size: 14px; }}
    QLabel#muted {{ color: palette(placeholder-text); }}
    QFrame#dropCard {{
        border: 2px dashed palette(mid); border-radius: 14px; background: palette(base);
    }}
    QGroupBox {{ border: 1px solid palette(mid); border-radius: 8px; margin-top: 10px; padding: 12px 10px 8px 10px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; font-weight: 600; }}
    """
