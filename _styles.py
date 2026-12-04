"""Общие цвета и стили элементов для GUI-утилит на PySide6.

Имя файла начинается с «_», поэтому build_utils.sh не считает его
отдельной утилитой. PyInstaller включает модуль автоматически, так как
он импортируется из скриптов утилит.

Использование:

    from _styles import ACCENT_BUTTON_STYLE, DARK_STYLE, apply_dark_theme

    app = QApplication(sys.argv)
    apply_dark_theme(app)
    ...
    self.start_btn.setStyleSheet(ACCENT_BUTTON_STYLE)
"""

from PySide6.QtGui import QColor, QPalette

# ---------- Палитра кнопок ----------
BTN_IDLE_BG = "#2d2d30"
BTN_IDLE_HOVER = "#3a3a3f"
BTN_IDLE_PRESSED = "#252526"

BTN_DONE_BG = "#0e639c"
BTN_DONE_HOVER = "#1177bb"
BTN_DONE_PRESSED = "#0b4f7d"

# ---------- Отдельные стили кнопок ----------

# Главная (акцентная) кнопка запуска.
ACCENT_BUTTON_STYLE = """
QPushButton {
    background-color: #2f7fe0;
    color: white;
    font-weight: 600;
    border: 1px solid #2f7fe0;
    border-radius: 6px;
    padding: 9px 16px;
}
QPushButton:hover  { background-color: #3f8ceb; border-color: #3f8ceb; }
QPushButton:pressed { background-color: #2568b8; border-color: #2568b8; }
QPushButton:disabled {
    background-color: #252526;
    color: #6a6a6a;
    border-color: #2f2f33;
}
"""

# Обычная кнопка.
BUTTON_IDLE_STYLE = f"""
QPushButton {{
    background-color: {BTN_IDLE_BG};
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 8px 14px;
    color: #e0e0e0;
}}
QPushButton:hover {{
    background-color: {BTN_IDLE_HOVER};
    border-color: #4f4f57;
}}
QPushButton:pressed {{
    background-color: {BTN_IDLE_PRESSED};
}}
QPushButton:disabled {{
    background-color: #252526;
    color: #6a6a6a;
    border-color: #2f2f33;
}}
"""

# Кнопка с результатом («Открыть папку» после завершения).
BUTTON_DONE_STYLE = f"""
QPushButton {{
    background-color: {BTN_DONE_BG};
    border: 1px solid #1177bb;
    border-radius: 6px;
    padding: 8px 14px;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {BTN_DONE_HOVER};
    border-color: #1a8ad4;
}}
QPushButton:pressed {{
    background-color: {BTN_DONE_PRESSED};
}}
QPushButton:disabled {{
    background-color: #252526;
    color: #6a6a6a;
    border-color: #2f2f33;
}}
"""

# ---------- Общая тёмная тема ----------

DARK_STYLE = f"""
QWidget {{
    background-color: #1e1e1e;
    color: #d4d4d4;
    font-size: 13px;
}}
DropZone {{
    border: 2px dashed #555;
    border-radius: 10px;
    background-color: #252526;
}}
DropZone[dragActive="true"] {{
    border-color: #3b82f6;
    background-color: #1e2a3a;
}}
DropZone QLabel {{
    background: transparent;
    color: #9a9a9a;
}}
QLabel#hint {{
    color: #8a8a8a;
    font-size: 12px;
}}
QLabel#status {{
    color: #c8c8c8;
    font-size: 12px;
}}
QLabel#title {{
    font-size: 14pt;
    font-weight: 600;
    color: #ffffff;
    padding: 6px 0;
}}
QFrame#separator {{
    background-color: #333333;
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QLineEdit {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 7px 9px;
    color: #e0e0e0;
    selection-background-color: #264f78;
}}
QLineEdit:focus {{
    border-color: #3b82f6;
}}
QTextEdit {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 6px;
    color: #c8c8c8;
    selection-background-color: #264f78;
}}
QPlainTextEdit {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 6px;
    color: #c8c8c8;
    selection-background-color: #264f78;
    font-family: "Consolas", "Courier New", monospace;
}}
QPlainTextEdit:focus {{
    border-color: #3b82f6;
}}
QListWidget {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 4px;
    color: #c8c8c8;
    outline: none;
}}
QListWidget::item {{
    padding: 4px 8px;
    border-radius: 4px;
}}
QListWidget::item:selected {{
    background-color: #264f78;
    color: #ffffff;
}}
QListWidget::item:hover {{
    background-color: #2a2d2e;
}}
QPushButton {{
    background-color: {BTN_IDLE_BG};
    border: 1px solid #3f3f46;
    border-radius: 6px;
    padding: 8px 14px;
    color: #e0e0e0;
}}
QPushButton:hover {{
    background-color: {BTN_IDLE_HOVER};
    border-color: #4f4f57;
}}
QPushButton:pressed {{
    background-color: {BTN_IDLE_PRESSED};
}}
QPushButton:disabled {{
    background-color: #252526;
    color: #6a6a6a;
    border-color: #2f2f33;
}}
QComboBox {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 6px 9px;
    color: #e0e0e0;
}}
QComboBox:focus {{
    border-color: #3b82f6;
}}
QComboBox:disabled {{
    background-color: #252526;
    color: #6a6a6a;
    border-color: #2f2f33;
}}
QComboBox QAbstractItemView {{
    background-color: #252526;
    color: #e0e0e0;
    border: 1px solid #3a3a3a;
    selection-background-color: #264f78;
    outline: none;
}}
QCheckBox {{
    background: transparent;
    color: #c8c8c8;
    spacing: 8px;
}}
QRadioButton {{
    background: transparent;
    color: #c8c8c8;
    spacing: 8px;
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid #4f4f57;
    border-radius: 8px;
    background: #1b1b1b;
}}
QRadioButton::indicator:checked {{
    background: #3b82f6;
    border-color: #3b82f6;
}}
QProgressBar {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 5px;
    height: 14px;
    text-align: center;
    color: #e0e0e0;
}}
QProgressBar::chunk {{
    background-color: #3b82f6;
    border-radius: 4px;
}}
QStatusBar {{
    background-color: #1e1e1e;
    color: #8a8a8a;
}}
QScrollBar:vertical {{
    background: #1e1e1e;
    width: 12px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: #3c3c3c;
    min-height: 20px;
    border-radius: 6px;
}}
QScrollBar::handle:vertical:hover {{
    background: #505050;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background-color: #1e1e1e;
    height: 12px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background-color: #3c3c3c;
    min-width: 20px;
    border-radius: 6px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: #505050;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
"""


def dark_palette() -> QPalette:
    """Тёмная палитра для нативных элементов и диалогов."""
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#1e1e1e"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#d4d4d4"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#1b1b1b"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#252526"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#252526"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#e0e0e0"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#d4d4d4"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8a8a8a"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#2d2d30"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e0e0e0"))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ff5050"))
    palette.setColor(QPalette.ColorRole.Link, QColor("#3b82f6"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#264f78"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#6a6a6a")
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.ButtonText,
        QColor("#6a6a6a"),
    )
    return palette


def apply_dark_theme(app):
    """Применяет Fusion, тёмную палитру и общую тему к приложению."""
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(DARK_STYLE)
