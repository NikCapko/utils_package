"""Общие темы (тёмная и светлая), палитра, стили кнопок и переключатель темы.

Имя файла начинается с «_», поэтому build_utils.sh не считает его
отдельной утилитой. PyInstaller включает модуль автоматически, так как
он импортируется из скриптов утилит.

Тема общая для всех утилит: выбор сохраняется в
~/.config/utils-launcher/theme.json, поэтому после переключения в одном
окне остальные утилиты при следующем запуске откроются в той же теме.

Использование:

    from _styles import accent_button_style, add_theme_toggle, apply_theme

    app = QApplication(sys.argv)
    apply_theme(app)
    ...
    self.start_btn.setStyleSheet(accent_button_style())
    ...
    add_theme_toggle(layout)   # кнопка «солнце/луна» в правом нижнем углу

Стили кнопок нужно брать через функции (accent_button_style и т. п.), а не
хранить как константы: они зависят от текущей темы.
"""

import json
import math
import os
import string
import sys
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QFileSystemWatcher,
    QObject,
    QPointF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QHBoxLayout, QToolButton, QWidget

THEME_DARK = "dark"
THEME_LIGHT = "light"
THEMES = (THEME_DARK, THEME_LIGHT)

# ---------- Палитры тем ----------
# Ключи одинаковые у обеих тем; `$ключ` в QSS ниже заменяется на значение.

DARK_COLORS = {
    "window": "#1e1e1e",
    "window_text": "#d4d4d4",
    "panel": "#252526",
    "field": "#1b1b1b",
    "border": "#3a3a3a",
    "text": "#e0e0e0",
    "text_soft": "#c8c8c8",
    "muted": "#8a8a8a",
    "title": "#ffffff",
    "separator": "#333333",
    "button_bg": "#2d2d30",
    "button_hover": "#3a3a3f",
    "button_border": "#3f3f46",
    "button_hover_border": "#4f4f57",
    "disabled_text": "#6a6a6a",
    "disabled_border": "#2f2f33",
    "accent": "#3b82f6",
    "selection": "#264f78",
    "selected_text": "#ffffff",
    "item_hover": "#2a2d2e",
    "drop_border": "#555",
    "drop_text": "#9a9a9a",
    "drop_active_bg": "#1e2a3a",
    "radio_border": "#4f4f57",
    "scroll_handle": "#3c3c3c",
    "scroll_handle_hover": "#505050",
    "bright": "#ff5050",
}

LIGHT_COLORS = {
    "window": "#f3f3f3",
    "window_text": "#1e1e1e",
    "panel": "#e4e4e4",
    "field": "#ffffff",
    "border": "#c4c4c4",
    "text": "#1e1e1e",
    "text_soft": "#2b2b2b",
    "muted": "#6e6e6e",
    "title": "#111111",
    "separator": "#c8c8c8",
    "button_bg": "#e1e1e1",
    "button_hover": "#d0d0d0",
    "button_border": "#adadad",
    "button_hover_border": "#8a8a8a",
    "disabled_text": "#9a9a9a",
    "disabled_border": "#d0d0d0",
    "accent": "#2f7fe0",
    "selection": "#cfe3f7",
    "selected_text": "#111111",
    "item_hover": "#e5e5e5",
    "drop_border": "#a0a0a0",
    "drop_text": "#5a5a5a",
    "drop_active_bg": "#dbeafe",
    "radio_border": "#8a8a8a",
    "scroll_handle": "#c4c4c4",
    "scroll_handle_hover": "#a0a0a0",
    "bright": "#c62828",
}

_QSS = string.Template(
    """
QWidget {
    /* Фон окна берётся из палитры (QPalette.Window). В QSS его задавать
       нельзя: background-color у QWidget перекрывает подсветку текущего
       пункта в выпадающих списках QComboBox. */
    color: $window_text;
    font-size: 13px;
}
DropZone {
    border: 2px dashed $drop_border;
    border-radius: 10px;
    background-color: $panel;
}
DropZone[dragActive="true"] {
    border-color: $accent;
    background-color: $drop_active_bg;
}
DropZone QLabel {
    background: transparent;
    color: $drop_text;
}
QLabel#hint {
    color: $muted;
    font-size: 12px;
}
QLabel#status {
    color: $text_soft;
    font-size: 12px;
}
QLabel#title {
    font-size: 14pt;
    font-weight: 600;
    color: $title;
    padding: 6px 0;
}
QFrame#separator {
    background-color: $separator;
    max-height: 1px;
    min-height: 1px;
    border: none;
}
QLineEdit {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 7px 9px;
    color: $text;
    selection-background-color: $selection;
}
QLineEdit:focus {
    border-color: $accent;
}
QTextEdit {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px;
    color: $text_soft;
    selection-background-color: $selection;
}
QSpinBox {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 5px 22px 5px 6px;
    color: $text;
    selection-background-color: $selection;
}
QSpinBox:focus {
    border-color: $accent;
}
QSpinBox:disabled {
    background-color: $panel;
    color: $disabled_text;
    border-color: $disabled_border;
}
QPlainTextEdit {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px;
    color: $text_soft;
    selection-background-color: $selection;
    font-family: "Consolas", "Courier New", monospace;
}
QPlainTextEdit:focus {
    border-color: $accent;
}
QListWidget {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px;
    color: $text_soft;
    outline: none;
}
QListWidget::item {
    padding: 4px 8px;
    border-radius: 4px;
}
QListWidget::item:selected {
    background-color: $selection;
    color: $selected_text;
}
QListWidget::item:hover {
    background-color: $item_hover;
}
QTreeWidget {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px;
    color: $text_soft;
    outline: none;
}
QTreeWidget::item {
    padding: 4px 8px;
    border-radius: 4px;
}
QTreeWidget::item:hover {
    background-color: $item_hover;
}
QTreeWidget::item:selected {
    background-color: $selection;
    color: $selected_text;
}
QHeaderView::section {
    background-color: $panel;
    color: $text;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px 8px;
}
QSplitter::handle {
    background-color: $window;
}
QSplitter::handle:vertical {
    height: 6px;
}
QPushButton {
    background-color: $button_bg;
    border: 1px solid $button_border;
    border-radius: 6px;
    padding: 8px 14px;
    color: $text;
}
QPushButton:hover {
    background-color: $button_hover;
    border-color: $button_hover_border;
}
QPushButton:pressed {
    background-color: $panel;
}
QPushButton:disabled {
    background-color: $panel;
    color: $disabled_text;
    border-color: $disabled_border;
}
QComboBox {
    /* Фон не задаём в QSS: с background-color Qt перестаёт рисовать
       подсветку текущего пункта в выпадающем списке. Цвет поля приходит
       из палитры (QPalette.Base). */
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px 28px 6px 9px;
    min-height: 22px;
    color: $text;
}
QComboBox:hover {
    border-color: $button_hover_border;
}
QComboBox:focus {
    border-color: $accent;
}
QComboBox:disabled {
    background-color: $panel;
    color: $disabled_text;
    border-color: $disabled_border;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 26px;
    border: none;
}
QComboBox::down-arrow {
    image: url("$combo_down");
    width: 11px;
    height: 7px;
}
QComboBox::down-arrow:disabled {
    image: url("$combo_down_off");
    width: 11px;
    height: 7px;
}
QComboBox QAbstractItemView {
    background-color: $panel;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px;
    outline: none;
    selection-background-color: $selection;
    selection-color: $selected_text;
}
QComboBox QAbstractItemView::item {
    background-color: $panel;
    min-height: 24px;
    padding: 2px 8px;
    border-radius: 4px;
}
QComboBox QAbstractItemView::item:hover {
    background-color: $item_hover;
}
QComboBox QAbstractItemView::item:selected {
    background-color: $selection;
    color: $selected_text;
}
QCheckBox {
    background: transparent;
    color: $text_soft;
    spacing: 8px;
}
QRadioButton {
    background: transparent;
    color: $text_soft;
    spacing: 8px;
}
QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid $radio_border;
    border-radius: 8px;
    background: $field;
}
QRadioButton::indicator:checked {
    background: $accent;
    border-color: $accent;
}
QProgressBar {
    background-color: $field;
    border: 1px solid $border;
    border-radius: 5px;
    height: 14px;
    text-align: center;
    color: $text;
}
QProgressBar::chunk {
    background-color: $accent;
    border-radius: 4px;
}
QStatusBar {
    background-color: $window;
    color: $muted;
}
QScrollBar:vertical {
    background: $window;
    width: 12px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: $scroll_handle;
    min-height: 20px;
    border-radius: 6px;
}
QScrollBar::handle:vertical:hover {
    background: $scroll_handle_hover;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background-color: $window;
    height: 12px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background-color: $scroll_handle;
    min-width: 20px;
    border-radius: 6px;
}
QScrollBar::handle:horizontal:hover {
    background-color: $scroll_handle_hover;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
"""
)

# Строки стиля собираются в style_for(): к цветам добавляются пути
# к PNG-стрелкам (они зависят от темы и лежат в кэше).

# ---------- Стрелки QSpinBox ----------
# Если поле оформлено через QSS, Qt перестаёт рисовать стрелки кнопок сам,
# поэтому стрелки рисуются в PNG под текущую тему и подставляются в стиль.

_SPIN_QSS = string.Template(
    """
QSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border: none;
    border-left: 1px solid $border;
    border-top-right-radius: 5px;
    background-color: $button_bg;
}
QSpinBox::up-button:hover { background-color: $button_hover; }
QSpinBox::up-button:pressed { background-color: $panel; }
QSpinBox::up-button:disabled { background-color: $panel; }
QSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border: none;
    border-left: 1px solid $border;
    border-bottom-right-radius: 5px;
    background-color: $button_bg;
}
QSpinBox::down-button:hover { background-color: $button_hover; }
QSpinBox::down-button:pressed { background-color: $panel; }
QSpinBox::down-button:disabled { background-color: $panel; }
QSpinBox::up-arrow {
    image: url("$up");
    width: 11px;
    height: 7px;
}
QSpinBox::up-arrow:disabled {
    image: url("$up_off");
    width: 11px;
    height: 7px;
}
QSpinBox::down-arrow {
    image: url("$down");
    width: 11px;
    height: 7px;
}
QSpinBox::down-arrow:disabled {
    image: url("$down_off");
    width: 11px;
    height: 7px;
}
"""
)


# Версия геометрии стрелок: при изменении рисунка имя файла в кэше меняется.
_SPIN_ARROW_VERSION = 1


def _cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(xdg) / "utils-launcher"


def _draw_spin_arrow(path: Path, color: str, up: bool) -> bool:
    """Рисует треугольник-стрелку и сохраняет его в PNG."""
    # Канва 32×20 повторяет пропорции картинки в QSS (11×7 px).
    pixmap = QPixmap(32, 20)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    arrow = QPainterPath()
    if up:
        arrow.moveTo(3, 17)
        arrow.lineTo(29, 17)
        arrow.lineTo(16, 3)
    else:
        arrow.moveTo(3, 3)
        arrow.lineTo(29, 3)
        arrow.lineTo(16, 17)
    arrow.closeSubpath()
    painter.drawPath(arrow)
    painter.end()
    return pixmap.save(str(path), "PNG")


def _spin_style(theme: str) -> str:
    """Стиль кнопок QSpinBox со стрелками; пустая строка при сбое."""
    colors = LIGHT_COLORS if theme == THEME_LIGHT else DARK_COLORS
    directory = _cache_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ""

    paths: dict[str, str] = {}
    for name, up in (("up", True), ("down", False)):
        for key, state in (("text", ""), ("disabled_text", "_off")):
            color = colors[key]
            path = directory / (
                f"spin_v{_SPIN_ARROW_VERSION}_{name}{state}_{theme}_"
                f"{color.lstrip('#')}.png"
            )
            if not path.is_file() and not _draw_spin_arrow(path, color, up):
                return ""
            paths[f"{name}{state}"] = path.as_posix()

    return _SPIN_QSS.substitute({**colors, **paths})


# ---------- Стрелка QComboBox ----------
# Причина та же, что и у QSpinBox: с кастомным QSS Qt не рисует стрелку
# сам, поэтому она тоже сохраняется в PNG под текущую тему.
_COMBO_ARROW_VERSION = 1


def _combo_arrows(theme: str) -> dict[str, str]:
    """Пути к PNG-стрелкам QComboBox; пустые строки при сбое."""
    colors = LIGHT_COLORS if theme == THEME_LIGHT else DARK_COLORS
    paths = {"combo_down": "", "combo_down_off": ""}
    directory = _cache_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        return paths

    for key, suffix in (("text", ""), ("disabled_text", "_off")):
        color = colors[key]
        path = directory / (
            f"combo_v{_COMBO_ARROW_VERSION}{suffix}_{theme}_"
            f"{color.lstrip('#')}.png"
        )
        if not path.is_file() and not _draw_spin_arrow(path, color, up=False):
            return paths
        paths[f"combo_down{suffix}"] = path.as_posix()
    return paths


# ---------- Стили кнопок ----------

_ACCENT_BUTTON = string.Template(
    """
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
    background-color: $panel;
    color: $disabled_text;
    border-color: $disabled_border;
}
"""
)

# Обычная кнопка.
_BUTTON_IDLE = string.Template(
    """
QPushButton {
    background-color: $button_bg;
    border: 1px solid $button_border;
    border-radius: 6px;
    padding: 8px 14px;
    color: $text;
}
QPushButton:hover {
    background-color: $button_hover;
    border-color: $button_hover_border;
}
QPushButton:pressed {
    background-color: $panel;
}
QPushButton:disabled {
    background-color: $panel;
    color: $disabled_text;
    border-color: $disabled_border;
}
"""
)

# Кнопка с результатом («Открыть папку» после завершения).
_BUTTON_DONE = string.Template(
    """
QPushButton {
    background-color: #0e639c;
    border: 1px solid #1177bb;
    border-radius: 6px;
    padding: 8px 14px;
    color: #ffffff;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #1177bb;
    border-color: #1a8ad4;
}
QPushButton:pressed {
    background-color: #0b4f7d;
}
QPushButton:disabled {
    background-color: $panel;
    color: $disabled_text;
    border-color: $disabled_border;
}
"""
)


def _build_button_styles(colors: dict) -> dict:
    return {
        "accent": _ACCENT_BUTTON.substitute(colors),
        "idle": _BUTTON_IDLE.substitute(colors),
        "done": _BUTTON_DONE.substitute(colors),
    }


_BUTTON_STYLES = {
    THEME_DARK: _build_button_styles(DARK_COLORS),
    THEME_LIGHT: _build_button_styles(LIGHT_COLORS),
}

# Текст стиля -> имя, чтобы при смене темы обновить уже назначенные стили.
_STYLE_NAMES = {
    qss: name for styles in _BUTTON_STYLES.values() for name, qss in styles.items()
}

# ---------- Текущая тема ----------


def _config_path() -> Path:
    """Файл с выбранной темой: $XDG_CONFIG_HOME/utils-launcher/theme.json."""
    xdg = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(xdg) / "utils-launcher" / "theme.json"


def _read_saved_theme() -> str | None:
    """Тема из файла либо None, если файла нет или он читается с ошибкой."""
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    theme = data.get("theme") if isinstance(data, dict) else None
    return theme if theme in THEMES else None


def _load_saved_theme() -> str:
    return _read_saved_theme() or THEME_DARK


def _save_theme(theme: str) -> None:
    """Записывает тему атомарно (через временый файл), чтобы другие
    запущенные утилиты не прочитали недописанный файл."""
    path = _config_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            json.dumps({"theme": theme}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        print(f"Не удалось сохранить тему: {exc}", file=sys.stderr)


_current_theme = _load_saved_theme()


class _ThemeNotifier(QObject):
    changed = Signal(str)


_notifier = _ThemeNotifier()

# Сигнал theme_changed(str) срабатывает в приложении после каждой смены темы.
# Ссылку на _notifier обязательно сохраняем: иначе Python удалит объект,
# и сигнал перестанет работать.
theme_changed = _notifier.changed

# Следит за каталогом с theme.json: тогда тема, переключённая в одном окне,
# сразу применяется в остальных открытых утилитах. Создаётся лениво —
# уже при запущенном QApplication.
_theme_watcher: QFileSystemWatcher | None = None


def _watch_saved_theme() -> None:
    global _theme_watcher
    directory = str(_config_path().parent)
    try:
        Path(directory).mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    if _theme_watcher is None:
        _theme_watcher = QFileSystemWatcher()
        _theme_watcher.directoryChanged.connect(
            lambda _path: QTimer.singleShot(30, _apply_saved_theme)
        )
    if directory not in _theme_watcher.directories():
        _theme_watcher.addPath(directory)


def _apply_saved_theme() -> None:
    """Применяет тему из файла, если она отличается от текущей."""
    saved = _read_saved_theme()
    app = QApplication.instance()
    if saved is not None and saved != _current_theme and app is not None:
        apply_theme(app, saved)


def current_theme() -> str:
    """Активная тема: THEME_DARK или THEME_LIGHT."""
    return _current_theme


def theme_colors() -> dict:
    """Цвета активной темы — для кода, который рисует вручную (QPainter)."""
    return LIGHT_COLORS if _current_theme == THEME_LIGHT else DARK_COLORS


def style_for(theme: str) -> str:
    """Полный QSS темы: цвета палитры плюс PNG-стрелки для полей."""
    colors = LIGHT_COLORS if theme == THEME_LIGHT else DARK_COLORS
    return _QSS.substitute({**colors, **_combo_arrows(theme)})


def accent_button_style() -> str:
    """Главная (акцентная) кнопка запуска."""
    return _BUTTON_STYLES[_current_theme]["accent"]


def button_idle_style() -> str:
    """Обычная кнопка."""
    return _BUTTON_STYLES[_current_theme]["idle"]


def button_done_style() -> str:
    """Кнопка с результатом («Открыть папку» после завершения)."""
    return _BUTTON_STYLES[_current_theme]["done"]


def _palette(colors: dict) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(colors["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(colors["window_text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(colors["field"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["panel"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["panel"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(colors["window_text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors["muted"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(colors["button_bg"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
    palette.setColor(QPalette.ColorRole.BrightText, QColor(colors["bright"]))
    palette.setColor(QPalette.ColorRole.Link, QColor(colors["accent"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(colors["selection"]))
    palette.setColor(
        QPalette.ColorRole.HighlightedText, QColor(colors["selected_text"])
    )
    palette.setColor(
        QPalette.ColorGroup.Inactive,
        QPalette.ColorRole.Highlight,
        QColor(colors["selection"]),
    )
    palette.setColor(
        QPalette.ColorGroup.Inactive,
        QPalette.ColorRole.HighlightedText,
        QColor(colors["selected_text"]),
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Text,
        QColor(colors["disabled_text"]),
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.ButtonText,
        QColor(colors["disabled_text"]),
    )
    return palette


def _restyle_buttons(app) -> None:
    """Заменяет назначенные кнопкам стили на варианты новой темы."""
    for widget in app.allWidgets():
        try:
            name = _STYLE_NAMES.get(widget.styleSheet())
        except RuntimeError:  # виджет уже удалён
            continue
        if name is not None:
            widget.setStyleSheet(_BUTTON_STYLES[_current_theme][name])


def apply_theme(app, theme: str | None = None) -> str:
    """Применяет тему (по умолчанию — сохранённую) и возвращает её имя."""
    global _current_theme
    if theme in THEMES:
        _current_theme = theme

    if app.style().objectName() != "Fusion":
        app.setStyle("Fusion")
    app.setPalette(_palette(theme_colors()))
    app.setStyleSheet(style_for(_current_theme) + _spin_style(_current_theme))
    _restyle_buttons(app)
    for widget in app.allWidgets():
        widget.update()
    _watch_saved_theme()
    theme_changed.emit(_current_theme)
    return _current_theme


def toggle_theme(app) -> str:
    """Переключает тёмную/светлую тему, применяет и запоминает выбор."""
    new_theme = THEME_LIGHT if _current_theme == THEME_DARK else THEME_DARK
    apply_theme(app, new_theme)
    _save_theme(new_theme)
    return new_theme


# ---------- Иконка и кнопка переключения ----------


def _draw_sun(painter: QPainter, color: QColor) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(QPointF(10, 10), 3.6, 3.6)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for i in range(8):
        angle = math.radians(i * 45)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        painter.drawLine(
            QPointF(10 + cos_a * 6.2, 10 + sin_a * 6.2),
            QPointF(10 + cos_a * 8.8, 10 + sin_a * 8.8),
        )


def _draw_moon(painter: QPainter, color: QColor) -> None:
    moon = QPainterPath()
    moon.addEllipse(QPointF(10, 10), 8, 8)
    bite = QPainterPath()
    bite.addEllipse(QPointF(12.8, 7.2), 7, 7)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(moon.subtracted(bite))


_ICON_CACHE: dict = {}


def theme_icon(theme: str, ratio: float = 1.0) -> QIcon:
    """Солнце для тёмной темы, луна — для светлой."""
    key = (theme, ratio)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]

    size = 20
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(theme_colors()["window_text"])
    if theme == THEME_DARK:
        _draw_sun(painter, color)
    else:
        _draw_moon(painter, color)
    painter.end()

    _ICON_CACHE[key] = QIcon(pixmap)
    return _ICON_CACHE[key]


class ThemeToggleButton(QToolButton):
    """Круглая кнопка «солнце/луна»; по клику переключает тему приложения."""

    SIZE = 32

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("themeToggle")
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            """
            QToolButton {
                background-color: rgba(128, 128, 128, 0.20);
                border: none;
                border-radius: 16px;
            }
            QToolButton:hover { background-color: rgba(128, 128, 128, 0.38); }
            QToolButton:pressed { background-color: rgba(128, 128, 128, 0.55); }
            """
        )
        self.clicked.connect(self._on_clicked)
        theme_changed.connect(self._on_theme_changed)
        self._on_theme_changed(current_theme())

    def _on_clicked(self, _checked: bool = False):
        app = QApplication.instance()
        if app is not None:
            toggle_theme(app)

    def _on_theme_changed(self, theme: str):
        ratio = self.devicePixelRatioF() or 1.0
        self.setIcon(theme_icon(theme, ratio))
        target = "светлую" if theme == THEME_DARK else "тёмную"
        self.setToolTip(f"Переключить на {target} тему")

    def event(self, event):
        # На экранах с высоким DPI перерисовываем иконку в новом масштабе.
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._on_theme_changed(current_theme())
        return super().event(event)


def add_theme_toggle(layout) -> ThemeToggleButton:
    """Добавляет в конец layout строку с кнопкой темы в правом нижнем углу."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.addStretch(1)
    toggle = ThemeToggleButton(layout.parentWidget())
    row.addWidget(toggle, 0, Qt.AlignmentFlag.AlignRight)
    layout.addLayout(row)
    return toggle
