#!/home/nikolay/Projects/utils_package/.venv/bin/python
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

UTILS_DIR = Path("/home/nikolay/Projects/utils_package/")

# (отображаемое имя, имя файла, [опционально] иконка)
TOOLS = [
    ("book_description_correct", "book_description_correct.py"),
    ("case_converter", "case_converter.py"),
    ("pdf_image_extractor", "pdf_image_extractor.py"),
    ("images_to_pdf", "images_to_pdf.py"),
    ("unicode_escape", "unicode_escape.py"),
    ("translit_converter", "translit_converter.py"),
]


# ---------------------------------------------------------------- тема
DARK_QSS = """
QWidget {
    background-color: #1e1e1e;
    color: #e0e0e0;
    font-family: "Segoe UI", "Noto Sans", sans-serif;
    font-size: 10pt;
}

QLabel#title {
    font-size: 14pt;
    font-weight: 600;
    color: #ffffff;
    padding: 6px 0;
}

QLabel#hint {
    color: #9a9a9a;
    font-size: 9pt;
    padding-bottom: 6px;
}

QFrame#separator {
    background-color: #333333;
    max-height: 1px;
    min-height: 1px;
    border: none;
}

QPushButton {
    background-color: #2d2d30;
    color: #e0e0e0;
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 10px 16px;
    text-align: left;
    font-size: 10.5pt;
}
QPushButton:hover {
    background-color: #3a3a3d;
    border-color: #4a90e2;
}
QPushButton:pressed {
    background-color: #1f6feb;
    color: #ffffff;
    border-color: #1f6feb;
}
QPushButton:disabled {
    background-color: #252526;
    color: #6a6a6a;
    border-color: #2d2d30;
}
QPushButton:focus {
    outline: none;
    border-color: #4a90e2;
}

QScrollBar:vertical {
    background: #1e1e1e;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #3f3f46;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover { background: #4a90e2; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

QMessageBox {
    background-color: #252526;
}
"""


def apply_dark_theme(app: QApplication):
    """Применяет тёмную тему через QSS + палитру (для нативных диалогов)."""
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#1e1e1e"))
    palette.setColor(QPalette.WindowText, QColor("#e0e0e0"))
    palette.setColor(QPalette.Base, QColor("#252526"))
    palette.setColor(QPalette.AlternateBase, QColor("#2d2d30"))
    palette.setColor(QPalette.Text, QColor("#e0e0e0"))
    palette.setColor(QPalette.Button, QColor("#2d2d30"))
    palette.setColor(QPalette.ButtonText, QColor("#e0e0e0"))
    palette.setColor(QPalette.Highlight, QColor("#1f6feb"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor("#2d2d30"))
    palette.setColor(QPalette.ToolTipText, QColor("#e0e0e0"))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor("#6a6a6a"))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6a6a6a"))
    app.setPalette(palette)

    app.setStyleSheet(DARK_QSS)


# ---------------------------------------------------------------- окно
class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Лаунчер утилит")
        self.resize(420, 340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(10)

        title = QLabel("Утилиты")
        title.setObjectName("title")
        layout.addWidget(title)

        hint = QLabel("Нажмите на кнопку, чтобы запустить инструмент")
        hint.setObjectName("hint")
        layout.addWidget(hint)

        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFrameShape(QFrame.HLine)
        layout.addWidget(sep)

        for title_text, filename in TOOLS:
            btn = QPushButton(title_text)
            btn.setMinimumHeight(42)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, f=filename: self.run_tool(f))
            layout.addWidget(btn)

        layout.addStretch()

    def run_tool(self, filename: str):
        script = UTILS_DIR / filename
        if not script.exists():
            QMessageBox.warning(self, "Ошибка", f"Файл не найден:\n{script}")
            return

        try:
            subprocess.Popen(
                [sys.executable, str(script)],
                cwd=str(UTILS_DIR),
            )
        except OSError as e:
            QMessageBox.critical(self, "Ошибка запуска", str(e))


def main():
    app = QApplication(sys.argv)
    apply_dark_theme(app)
    w = Launcher()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
