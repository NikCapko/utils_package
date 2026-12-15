#!/usr/bin/env python3
import os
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


def utils_dir() -> Path:
    """Папка с утилитами, без привязки к имени пользователя.

    Порядок поиска:
    1. переменная окружения ``UTILS_DIR``;
    2. папка рядом с исполняемым файлом (сборка PyInstaller);
    3. папка этого скрипта (запуск из исходников).
    """
    env = os.environ.get("UTILS_DIR")
    if env:
        return Path(env).expanduser().resolve()

    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        # В macOS-сборке бинарник лежит внутри Name.app/Contents/MacOS,
        # а остальные утилиты — рядом с самим .app.
        if (
            sys.platform == "darwin"
            and exe.parent.name == "MacOS"
            and exe.parent.parent.name == "Contents"
        ):
            return exe.parents[3]
        return exe.parent

    return Path(__file__).resolve().parent


UTILS_DIR = utils_dir()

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
    ("download_counter", "download_counter.py"),
    ("links_downloader", "links_downloader.py"),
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
        name = Path(filename).stem
        script = UTILS_DIR / filename
        binary = UTILS_DIR / name
        mac_app = UTILS_DIR / f"{name}.app"

        if not getattr(sys, "frozen", False) and script.is_file():
            cmd = [sys.executable, str(script)]
        elif sys.platform == "darwin" and mac_app.is_dir():
            cmd = ["open", "-n", str(mac_app)]
        elif binary.is_file() and os.access(binary, os.X_OK):
            cmd = [str(binary)]
        else:
            QMessageBox.warning(
                self,
                "Ошибка",
                f"Не найден ни скрипт, ни бинарник утилиты:\n"
                f"{script}\n{binary}",
            )
            return

        try:
            subprocess.Popen(cmd, cwd=str(UTILS_DIR))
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
