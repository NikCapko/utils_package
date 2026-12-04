import re
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from _styles import accent_button_style, add_theme_toggle, apply_theme


class UnicodeDecoder(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Unicode Decoder")
        self.resize(500, 550)

        # Верхнее поле ввода
        self.input_edit = QTextEdit()
        self.input_edit.setPlaceholderText(
            r"Вставьте текст вида: \u0412\u0430\u043b\u0435\u0440\u0438\u044f"
        )

        # Кнопка по центру
        self.convert_btn = QPushButton("↓ Декодировать ↓")
        self.convert_btn.setFixedHeight(40)
        self.convert_btn.setStyleSheet(accent_button_style())
        self.convert_btn.clicked.connect(self.convert)

        # Нижнее поле вывода
        self.output_edit = QTextEdit()
        self.output_edit.setPlaceholderText("Результат появится здесь...")
        self.output_edit.setReadOnly(True)

        # Вертикальный layout
        main_layout = QVBoxLayout(self)
        main_layout.addWidget(QLabel("Исходный текст"))
        main_layout.addWidget(self.input_edit, 1)
        main_layout.addWidget(self.convert_btn, 0, Qt.AlignCenter)
        main_layout.addWidget(QLabel("Результат"))
        main_layout.addWidget(self.output_edit, 1)
        add_theme_toggle(main_layout)

    def convert(self):
        raw = self.input_edit.toPlainText()
        # Заменяем все \uXXXX на соответствующие символы
        decoded = re.sub(
            r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), raw
        )
        self.output_edit.setPlainText(decoded)


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    window = UnicodeDecoder()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
