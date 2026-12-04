import re
import sys

from PySide6.QtGui import QKeySequence, QShortcut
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

from _styles import accent_button_style, add_theme_toggle, apply_theme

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
        self.convert_btn.setStyleSheet(accent_button_style())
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

        add_theme_toggle(layout)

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
    apply_theme(app)
    window = CaseConverterWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
