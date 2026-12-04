import re
import sys

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from _styles import (
    accent_button_style,
    add_theme_toggle,
    apply_theme,
    theme_changed,
    theme_colors,
)


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self):
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self._editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.line_number_area = LineNumberArea(self)

        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)

        self.update_line_number_area_width(0)
        self.highlight_current_line()

        # Цвета подсветки и номеров строк зависят от темы
        theme_changed.connect(self._on_theme_changed)

    def line_number_area_width(self):
        digits = max(2, len(str(max(1, self.blockCount()))))
        space = 12 + self.fontMetrics().horizontalAdvance("9") * digits
        return space

    def update_line_number_area_width(self, _):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(
                0, rect.y(), self.line_number_area.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height())
        )

    def highlight_current_line(self):
        extra_selections = []
        if not self.isReadOnly():
            selection = QTextEdit.ExtraSelection()
            selection.format.setBackground(QColor(theme_colors()["item_hover"]))
            selection.format.setProperty(
                selection.format.FullWidthSelection, True
            ) if False else selection.format.setProperty(
                QTextEdit.ExtraSelection().format.Property.FullWidthSelection, True
            )
            selection.cursor = self.textCursor()
            selection.cursor.clearSelection()
            extra_selections.append(selection)
        self.setExtraSelections(extra_selections)

    def _on_theme_changed(self, _theme: str):
        """Перерисовывает подсветку строки и номера строк в новой теме."""
        self.highlight_current_line()
        self.line_number_area.update()

    def line_number_area_paint_event(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor(theme_colors()["panel"]))

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(
            self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        )
        bottom = top + round(self.blockBoundingRect(block).height())

        painter.setPen(QColor(theme_colors()["muted"]))
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                painter.drawText(
                    0,
                    top,
                    self.line_number_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignRight,
                    number,
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Исправление текста")
        self.resize(800, 600)

        central = QWidget()
        self.setCentralWidget(central)

        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Большое поле ввода с номерами строк
        self.text_edit = CodeEditor()
        self.text_edit.setPlaceholderText("Вставьте текст, который нужно исправить...")
        layout.addWidget(self.text_edit)

        # Кнопка "Исправить"
        self.fix_button = QPushButton("Исправить")
        self.fix_button.setMinimumHeight(40)
        self.fix_button.setStyleSheet(accent_button_style())
        self.fix_button.clicked.connect(self.fix_text)
        layout.addWidget(self.fix_button)

        add_theme_toggle(layout)

    def fix_text(self):
        text = self.text_edit.toPlainText()
        if not text.strip():
            return

        # Порядок важен: сначала убираем переносы после дефиса и запятой,
        # затем склеиваем перенесённые русские слова пробелом.
        text = re.sub(r"-\n", "", text)
        text = re.sub(r",\n", ",", text)
        text = re.sub(r"([а-яА-ЯёЁa-zA-Z])\n", r"\1 ", text)

        self.text_edit.setPlainText(text)


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
