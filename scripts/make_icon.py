"""Render the project SVG mark to a multi-resolution Windows ICO."""
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]


def main():
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QImage, QPainter
    from PyQt5.QtSvg import QSvgRenderer
    from PyQt5.QtWidgets import QApplication
    from PIL import Image
    app = QApplication.instance() or QApplication([])
    image = QImage(512, 512, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(str(ROOT / "assets" / "pocker_ai.svg")).render(painter)
    painter.end()
    path = ROOT / "assets" / "pocker_ai.png"
    if not image.save(str(path)):
        raise RuntimeError("Could not save application icon")
    with Image.open(path) as raster:
        raster.save(ROOT / "assets" / "pocker_ai.ico", format="ICO",
                    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("Icon:", ROOT / "assets" / "pocker_ai.ico")


if __name__ == "__main__":
    main()
