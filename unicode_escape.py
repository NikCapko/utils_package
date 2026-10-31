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


class UnicodeDecoder(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet("""
            QWidget {
                background-color: #2b2b2b;
                color: #e0e0e0;
            }
            QTextEdit {
                font-size: 14px;
                background-color: #1e1e1e;
                border: 1px solid #444;
                border-radius: 4px;
                padding: 4px;
            }
            QPushButton {
                background-color: #3a3a3a;
                border: 1px solid #555;
                border-radius: 6px;
                padding: 8px;
            }
            QPushButton:hover {
                background-color: #4a4a4a;
            }
            QPushButton:pressed {
                background-color: #2a2a2a;
            }
            QLabel {
                font-weight: bold;
            }
            QScrollBar:vertical {
                background: #1e1e1e;
                width: 12px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #3c3c3c;
                min-height: 20px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical:hover {
                background: #505050;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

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

    def convert(self):
        raw = self.input_edit.toPlainText()
        # Заменяем все \uXXXX на соответствующие символы
        decoded = re.sub(
            r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), raw
        )
        self.output_edit.setPlainText(decoded)


def main():
    app = QApplication(sys.argv)
    window = UnicodeDecoder()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
