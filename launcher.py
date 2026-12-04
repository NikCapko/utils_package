#!/home/nikolay/Projects/utils_package/.venv/bin/python
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from _styles import add_theme_toggle, apply_theme

UTILS_DIR = Path("/home/nikolay/Projects/utils_package/")

# (отображаемое имя, имя файла, [опционально] иконка)
TOOLS = [
    ("book_description_correct", "book_description_correct.py"),
    ("case_converter", "case_converter.py"),
    ("pdf_image_extractor", "pdf_image_extractor.py"),
    ("images_to_pdf", "images_to_pdf.py"),
    ("jwt_decoder", "jwt_decoder.py"),
    ("unicode_escape", "unicode_escape.py"),
    ("translit_converter", "translit_converter.py"),
    ("video_to_srt", "video_to_srt.py"),
    ("adb_commands", "adb_commands.py"),
]


# ---------------------------------------------------------------- окно
class Launcher(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Лаунчер утилит")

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
        add_theme_toggle(layout)

        # Высота подбирается по содержимому: список утилит может расти.
        self.resize(420, self.sizeHint().height())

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
    apply_theme(app)
    w = Launcher()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
