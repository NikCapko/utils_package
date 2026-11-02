import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# Таблица транслитерации (латиница -> кириллица)
TRANSLIT_TABLE = {
    "a": "а",
    "b": "б",
    "c": "ц",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "й",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "ы",
    "z": "з",
    "A": "А",
    "B": "Б",
    "C": "Ц",
    "D": "Д",
    "E": "Е",
    "F": "Ф",
    "G": "Г",
    "H": "Х",
    "I": "И",
    "J": "Й",
    "K": "К",
    "L": "Л",
    "M": "М",
    "N": "Н",
    "O": "О",
    "P": "П",
    "Q": "К",
    "R": "Р",
    "S": "С",
    "T": "Т",
    "U": "У",
    "V": "В",
    "W": "В",
    "X": "Кс",
    "Y": "Ы",
    "Z": "З",
    "sh": "ш",
    "Sh": "Ш",
    "SH": "Ш",
    "ts": "ц",
    "TS": "Ц",
    "Ts": "Ц",
    "ch": "ч",
    "Ch": "Ч",
    "CH": "Ч",
    "zh": "ж",
    "Zh": "Ж",
    "ZH": "Ж",
    "ya": "я",
    "Ya": "Я",
    "YA": "Я",
    "yu": "ю",
    "Yu": "Ю",
    "YU": "Ю",
    "yo": "ё",
    "Yo": "Ё",
    "YO": "Ё",
    "ye": "е",
    "Ye": "Е",
    "YE": "Е",
    "shch": "щ",
    "Shch": "Щ",
    "SHCH": "Щ",
    "'": "ь",
    '"': "ъ",
}

# Многобуквенные комбинации проверяем первыми (по убыванию длины)
MULTI_KEYS = sorted([k for k in TRANSLIT_TABLE if len(k) > 1], key=len, reverse=True)


def transliterate(text: str) -> str:
    """Транслитерация латиницы в кириллицу."""
    result = []
    i = 0
    n = len(text)
    while i < n:
        # Сначала пробуем найти многобуквенные комбинации
        matched = False
        for key in MULTI_KEYS:
            if text.startswith(key, i):
                result.append(TRANSLIT_TABLE[key])
                i += len(key)
                matched = True
                break
        if matched:
            continue
        # Затем одиночные символы
        ch = text[i]
        if ch in TRANSLIT_TABLE:
            result.append(TRANSLIT_TABLE[ch])
        else:
            result.append(
                ch
            )  # символы, не подлежащие транслитерации, оставляем как есть
        i += 1
    return "".join(result)


class TranslitApp(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Транслитератор Лат → Кир")
        self.resize(600, 700)
        self._setup_ui()
        self._apply_dark_theme()

    def _setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(10)

        # Заголовок
        title = QLabel("Транслитерация: латиница → кириллица")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 16px; font-weight: bold; padding: 5px;")
        main_layout.addWidget(title)

        # Верхнее поле — ввод (латиница)
        input_label = QLabel("Введите текст (латиница):")
        self.input_edit = QTextEdit()
        self.input_edit.setPlaceholderText("Например: Privet, mir!")
        main_layout.addWidget(input_label)
        main_layout.addWidget(self.input_edit, 1)

        # Кнопка по центру между полями
        button_layout = QHBoxLayout()
        self.translit_button = QPushButton("↓ Транслитерировать ↓")
        self.translit_button.setFixedHeight(45)
        self.translit_button.setStyleSheet(
            "QPushButton { font-size: 15px; font-weight: bold; }"
        )
        self.translit_button.clicked.connect(self._on_transliterate)
        button_layout.addStretch(1)
        button_layout.addWidget(self.translit_button, 3)
        button_layout.addStretch(1)
        main_layout.addLayout(button_layout)

        # Нижнее поле — результат (кириллица)
        output_label = QLabel("Результат (кириллица):")
        self.output_edit = QTextEdit()
        self.output_edit.setPlaceholderText("Здесь появится результат...")
        main_layout.addWidget(output_label)
        main_layout.addWidget(self.output_edit, 1)

    def _on_transliterate(self):
        text = self.input_edit.toPlainText()
        result = transliterate(text)
        self.output_edit.setPlainText(result)

    def _apply_dark_theme(self):
        dark_stylesheet = """
        QWidget {
            background-color: #2b2b2b;
            color: #e6e6e6;
            font-size: 14px;
        }
        QLabel {
            color: #dcdcdc;
            background-color: transparent;
        }
        QTextEdit {
            background-color: #1e1e1e;
            color: #f0f0f0;
            border: 1px solid #3c3c3c;
            border-radius: 6px;
            padding: 6px;
            selection-background-color: #3a6ea5;
        }
        QTextEdit:focus {
            border: 1px solid #5a8fd1;
        }
        QPushButton {
            background-color: #3a6ea5;
            color: #ffffff;
            border: none;
            border-radius: 8px;
        }
        QPushButton:hover {
            background-color: #4a7fb5;
        }
        QPushButton:pressed {
            background-color: #2c5680;
        }
        """
        self.setStyleSheet(dark_stylesheet)


def main():
    app = QApplication(sys.argv)
    window = TranslitApp()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
