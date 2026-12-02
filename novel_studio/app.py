"""小说翻译工作台入口：splash → 主窗口。"""

from __future__ import annotations

import os
import sys
from typing import List, Optional


def _splash_pixmap(dpr: float):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap

    w, h = 420, 190
    pixmap = QPixmap(int(w * dpr), int(h * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), 14, 14)
    painter.fillPath(path, QColor("#0f172a"))
    painter.setPen(QColor("#f8fafc"))
    font = QFont("Microsoft YaHei UI", 17)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRectF(0, 56, w, 40), Qt.AlignmentFlag.AlignCenter, "小说翻译工作台")
    painter.setPen(QColor("#94a3b8"))
    painter.setFont(QFont("Microsoft YaHei UI", 10))
    painter.drawText(QRectF(0, 104, w, 30), Qt.AlignmentFlag.AlignCenter, "正在启动…")
    painter.end()
    return pixmap


def launch_with_app(app, _argv: Optional[List[str]] = None):
    """在已有 QApplication 上显示 Splash 并构建 Novel Studio 主窗口。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QSplashScreen

    app.setApplicationName("NovelStudio")
    from .config import APP_ICON_PATH
    if APP_ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(APP_ICON_PATH)))

    splash = QSplashScreen(_splash_pixmap(app.devicePixelRatio()),
                           Qt.WindowType.WindowStaysOnTopHint)
    splash.show()
    app.processEvents()

    from .config import NovelConfig
    from .main_window import NovelMainWindow

    config = NovelConfig.load()
    window = NovelMainWindow(config)
    window.show()
    splash.finish(window)
    return window


def main(argv: Optional[List[str]] = None) -> int:
    # 必须在 PySide6 导入前执行（见 bootstrap）
    try:
        from manga_extract.studio.bootstrap import prepare_windows_dlls
        prepare_windows_dlls()
    except Exception:
        pass

    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    app = QApplication(argv if argv is not None else sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 9))
    _window = launch_with_app(app, argv)
    return app.exec()


def run(argv: Optional[List[str]] = None) -> None:
    code = main(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(int(code or 0))
