"""Сохраняет иконку с мордочкой Саввы: python tools/make_icon.py savva.ico"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from savva.art import PALETTES, Pose, draw_head  # noqa: E402


def main(out: str):
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    img = QImage(256, 256, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(128, 150)
    p.scale(3.4, 3.4)
    draw_head(p, 0, 0, Pose(look=(0, 0.2)), PALETTES["savva"])
    p.end()
    if not img.save(out):
        img.save(os.path.splitext(out)[0] + ".png")
        print("ICO not supported, saved PNG")
        return 1
    print("icon saved:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "savva.ico"))
