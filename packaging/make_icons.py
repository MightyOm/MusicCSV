"""Render the app icon (PNG sizes, .ico, and a macOS .iconset) using only PySide6.

Run:  python packaging/make_icons.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPolygonF

ROOT = Path(__file__).resolve().parent.parent
SIZES = (16, 32, 48, 64, 128, 256, 512, 1024)


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 100.0
    p.scale(s, s)

    gradient = QLinearGradient(0, 0, 100, 100)
    gradient.setColorAt(0, QColor("#7b88ff"))
    gradient.setColorAt(1, QColor("#4a3fd6"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(gradient))
    p.drawRoundedRect(QRectF(4, 4, 92, 92), 22, 22)

    white = QColor("white")
    p.setBrush(white)
    # note heads
    p.drawEllipse(QRectF(24, 60, 20, 15))
    p.drawEllipse(QRectF(54, 54, 20, 15))
    # stems
    p.drawRect(QRectF(40.5, 28, 4.5, 40))
    p.drawRect(QRectF(70.5, 22, 4.5, 40))
    # beam
    p.drawPolygon(QPolygonF([QPointF(40.5, 28), QPointF(75, 22), QPointF(75, 32), QPointF(40.5, 38)]))
    # table rows ("CSV") along the bottom
    p.setBrush(QColor(255, 255, 255, 170))
    p.drawRoundedRect(QRectF(22, 82, 56, 4), 2, 2)
    p.end()
    return img


def main() -> int:
    _app = QGuiApplication(sys.argv)  # keep a reference: Qt needs an application object to paint
    (ROOT / "assets").mkdir(exist_ok=True)
    iconset = ROOT / "assets" / "icon.iconset"
    iconset.mkdir(exist_ok=True)

    for size in SIZES:
        render(size).save(str(ROOT / "assets" / f"icon_{size}.png"))
    render(512).save(str(ROOT / "musiccsv" / "resources" / "icon.png"))

    # Windows .ico (Qt's ico writer stores one image; 256 px is what Windows scales from)
    ok = render(256).save(str(ROOT / "assets" / "icon.ico"))
    print("icon.ico written" if ok else "Qt could not write .ico on this platform")

    # macOS iconset -> run `iconutil -c icns assets/icon.iconset` on a Mac (build.py does it).
    for base in (16, 32, 128, 256, 512):
        render(base).save(str(iconset / f"icon_{base}x{base}.png"))
        render(base * 2).save(str(iconset / f"icon_{base}x{base}@2x.png"))
    print("Icons written to assets/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
