"""Рисует все позы котика в PNG — удобно смотреть арт без запуска приложения.

    python tools/render_preview.py preview.png
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter  # noqa: E402

from savva.art import PALETTES, Pose, draw_cat, heart_path  # noqa: E402

POSES = [
    ("стоит", Pose("stand", look=(0.6, -0.3))),
    ("шагает", Pose("stand", phase=0.25, stride=1.0, tail=1.0)),
    ("сидит", Pose("sit", look=(-0.4, 0.2))),
    ("печатает", Pose("type", paw=2, look=(0.3, 0.8))),
    ("довольный", Pose("sit", happy=True, mouth="open")),
    ("буханка", Pose("loaf", look=(-0.5, 0.4))),
    ("спит", Pose("sleep")),
    ("прыжок", Pose("air", vy=-0.8)),
    ("падает", Pose("fall", phase=0.3)),
    ("на руках", Pose("dangle", swing=12, look=(0, 0.5))),
]


def main(out: str, scale: float = 1.4):
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    cell_w, cell_h = int(150 * scale), int(150 * scale)
    pals = list(PALETTES.values())
    img = QImage(cell_w * len(POSES), cell_h * len(pals), QImage.Format_ARGB32)
    img.fill(QColor("#EEF1F5"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    font = QFont()
    font.setPixelSize(int(11 * scale))
    for r, pal in enumerate(pals):
        for c, (name, pose) in enumerate(POSES):
            x0, y0 = c * cell_w, r * cell_h
            p.save()
            p.setPen(QColor("#C9CED6"))
            p.drawLine(x0, y0 + int(cell_h * 0.82), x0 + cell_w, y0 + int(cell_h * 0.82))
            p.setFont(font)
            p.setPen(QColor("#5B6470"))
            p.drawText(x0 + 6, y0 + int(14 * scale), f"{pal.title}: {name}")
            p.translate(x0 + cell_w * 0.5, y0 + cell_h * 0.82)
            p.scale(scale * 0.9, scale * 0.9)
            draw_cat(p, pose, pal)
            p.restore()
    p.save()
    p.translate(20, img.height() - 20)
    p.setBrush(QColor("#FF6B8A"))
    p.setPen(Qt.NoPen)
    p.drawPath(heart_path(12))
    p.restore()
    p.end()
    img.save(out)
    print("saved", out, img.width(), "x", img.height())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "preview.png")
