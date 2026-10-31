import re
import sys

from PySide6.QtGui import QColor, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# ---------- функции преобразования регистра ----------


def sentence_case(text: str) -> str:
    """регистр предложений: заглавная после . ! ?"""
    out, upper_next = [], True
    for ch in text.lower():
        if upper_next and ch.isalpha():
            out.append(ch.upper())
            upper_next = False
        else:
            out.append(ch)
            if ch in ".!?":
                upper_next = True
    return "".join(out)


def title_case(text: str) -> str:
    """Регистр Каждого Слова"""
    return re.sub(r"\S+", lambda m: m.group(0).capitalize(), text)


def alternating_case(text: str) -> str:
    """заБорЧиком — чередование регистра букв"""
    out, upper = [], True
    for ch in text:
        if ch.isalpha():
            out.append(ch.upper() if upper else ch.lower())
            upper = not upper
        else:
            out.append(ch)
    return "".join(out)


def snake_case(text: str) -> str:
    s = re.sub(r"[^\w]+", "_", text.lower())
    return re.sub(r"_+", "_", s).strip("_")


def kebab_case(text: str) -> str:
    s = re.sub(r"[^\w]+", "-", text.lower())
    return re.sub(r"-+", "-", s).strip("-")


CONVERTERS = [
    str.upper,  # ВЕРХНИЙ
    str.lower,  # нижний
    title_case,  # Регистр Каждого Слова
    sentence_case,  # регистр предложений
    str.swapcase,  # иНВЕРСИЯ
    alternating_case,  # заБорЧиком
    snake_case,  # snake_case
    kebab_case,  # kebab-case
]


# ---------- тёмная тема ----------


def apply_dark_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(45, 45, 48))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(224, 224, 224))
    palette.setColor(QPalette.ColorRole.Base, QColor(30, 30, 33))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(40, 40, 43))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(50, 50, 54))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(224, 224, 224))
    palette.setColor(QPalette.ColorRole.Text, QColor(224, 224, 224))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(110, 110, 115))
    palette.setColor(QPalette.ColorRole.Button, QColor(53, 53, 58))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(224, 224, 224))
    palette.setColor(QPalette.ColorRole.BrightText, QColor(255, 80, 80))
    palette.setColor(QPalette.ColorRole.Link, QColor(60, 145, 230))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(60, 145, 230))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(120, 120, 124)
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.ButtonText,
        QColor(120, 120, 124),
    )
    app.setPalette(palette)


ACCENT_BUTTON_STYLE = """
QPushButton {
    background-color: #2f7fe0;
    color: white;
    font-weight: 600;
    border: none;
    border-radius: 6px;
    padding: 8px 18px;
}
QPushButton:hover  { background-color: #3f8ceb; }
QPushButton:pressed { background-color: #2568b8; }
"""


# ---------- главное окно ----------


class CaseConverterWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Смена регистра текста")
        self.resize(560, 440)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        layout.addWidget(QLabel("Исходный текст:"))
        self.input_edit = QPlainTextEdit()
        self.input_edit.setPlaceholderText("Введите или вставьте текст…")
        self.input_edit.setFixedHeight(120)
        layout.addWidget(self.input_edit)

        row = QHBoxLayout()
        row.addWidget(QLabel("Режим:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(
            [
                "ВЕРХНИЙ РЕГИСТР",
                "нижний регистр",
                "Регистр Каждого Слова",
                "регистр предложений",
                "иНВЕРСИЯ регистра",
                "заБорЧиком",
                "snake_case",
                "kebab-case",
            ]
        )
        row.addWidget(self.mode_combo, 1)

        self.convert_btn = QPushButton("Преобразовать")
        self.convert_btn.setStyleSheet(ACCENT_BUTTON_STYLE)
        self.convert_btn.clicked.connect(self.convert)
        row.addWidget(self.convert_btn)
        layout.addLayout(row)

        layout.addWidget(QLabel("Результат:"))
        self.output_edit = QPlainTextEdit()
        self.output_edit.setReadOnly(True)
        self.output_edit.setPlaceholderText("Здесь появится результат…")
        layout.addWidget(self.output_edit)

        self.copy_btn = QPushButton("Скопировать результат")
        self.copy_btn.clicked.connect(self.copy_result)
        layout.addWidget(self.copy_btn)

        # Ctrl+Enter — быстрое преобразование
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(seq), self)
            shortcut.activated.connect(self.convert)

    def convert(self):
        text = self.input_edit.toPlainText()
        if not text.strip():
            self.statusBar().showMessage("Введите текст для преобразования", 3000)
            return
        result = CONVERTERS[self.mode_combo.currentIndex()](text)
        self.output_edit.setPlainText(result)
        self.statusBar().showMessage(f"Готово! Символов: {len(text)}", 3000)

    def copy_result(self):
        QApplication.clipboard().setText(self.output_edit.toPlainText())
        self.statusBar().showMessage("Результат скопирован в буфер обмена", 3000)


def main():
    app = QApplication(sys.argv)
    apply_dark_theme(app)
    window = CaseConverterWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
