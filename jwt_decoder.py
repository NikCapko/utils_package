"""Декодер JWT: показывает заголовок, полезные данные и подпись токена.

Подпись не проверяется — утилита только декодирует содержимое.
"""

import base64
import binascii
import json
import re
import sys
from datetime import datetime

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from _styles import (
    THEME_DARK,
    THEME_LIGHT,
    accent_button_style,
    add_theme_toggle,
    apply_theme,
    current_theme,
    theme_changed,
)

# Стандартные временны́е claim'ы и их подписи.
TIME_CLAIMS = {
    "iat": "Выпущен",
    "nbf": "Действует с",
    "exp": "Истекает",
    "auth_time": "Аутентификация",
    "updated_at": "Обновлён",
}

# Цвета статуса для каждой темы.
STATUS_COLORS = {
    THEME_DARK: {
        "ok": "#4ec9b0",
        "warning": "#dcdcaa",
        "error": "#f48771",
        "muted": "#8a8a8a",
    },
    THEME_LIGHT: {
        "ok": "#0f7b6c",
        "warning": "#9a6700",
        "error": "#c62828",
        "muted": "#6e6e6e",
    },
}


def status_color(kind: str) -> str:
    """Цвет статуса для текущей темы."""
    return STATUS_COLORS[current_theme()][kind]


# ---------- декодирование токена ----------

def _b64url_decode(segment: str) -> str:
    """Декодирует base64url-сегмент JWT в строку UTF-8."""
    if not segment:
        raise ValueError("пустой сегмент токена")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", segment):
        raise ValueError("сегмент содержит недопустимые символы")
    padded = segment + "=" * (-len(segment) % 4)
    try:
        data = base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"некорректная base64url-строка: {exc}") from exc
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("сегмент не является текстом UTF-8") from exc


def _parse_json(text: str):
    """Возвращает (объект, None) или (None, текст ошибки)."""
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"Не удалось разобрать JSON: {exc}\n\n{text}"


def decode_jwt(raw: str) -> dict:
    """Разбирает JWT на заголовок, данные и подпись."""
    token = raw.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise ValueError("токен пуст")

    parts = token.split(".")
    if len(parts) == 5:
        raise ValueError(
            "похоже на JWE (зашифрованный токен), такие токены не поддерживаются"
        )
    if len(parts) not in (2, 3):
        raise ValueError(
            "JWT должен состоять из трёх частей, разделённых точками "
            f"(получено: {len(parts)})"
        )

    header_text = _b64url_decode(parts[0])
    payload_text = _b64url_decode(parts[1])
    signature = parts[2] if len(parts) == 3 else ""

    header, header_error = _parse_json(header_text)
    payload, payload_error = _parse_json(payload_text)

    return {
        "header": header,
        "header_text": header_text,
        "header_error": header_error,
        "payload": payload,
        "payload_text": payload_text,
        "payload_error": payload_error,
        "signature": signature,
    }


def _pretty(obj, fallback: str) -> str:
    """Форматирует JSON, а при ошибке показывает исходный текст."""
    if obj is None:
        return fallback
    return json.dumps(obj, ensure_ascii=False, indent=2)


# ---------- человекочитаемые даты ----------

def _to_timestamp(value):
    """Приводит значение claim'а к Unix-времени в секундах, если возможно."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
    elif isinstance(value, str) and re.fullmatch(r"-?\d+(\.\d+)?", value.strip()):
        timestamp = float(value.strip())
    else:
        return None
    # Некоторые сервисы кладут время в миллисекундах.
    if abs(timestamp) >= 100_000_000_000:
        timestamp /= 1000
    return timestamp


def _format_timestamp(timestamp: float) -> str:
    """Форматирует Unix-время в локальную дату с часовым поясом."""
    try:
        moment = datetime.fromtimestamp(timestamp).astimezone()
    except (OverflowError, OSError, ValueError):
        return "некорректная дата"

    offset = moment.utcoffset()
    if offset is None:
        zone = "UTC"
    else:
        total_minutes = int(offset.total_seconds()) // 60
        sign = "+" if total_minutes >= 0 else "-"
        hours, minutes = divmod(abs(total_minutes), 60)
        zone = f"UTC{sign}{hours:02d}:{minutes:02d}"
        tz_name = moment.tzname()
        if tz_name:
            zone = f"{zone}, {tz_name}"

    return f"{moment:%d.%m.%Y %H:%M:%S} ({zone})"


def _human_delta(seconds: float) -> str:
    """«через 2 ч 5 мин» / «3 дн назад»."""
    future = seconds >= 0
    total = int(abs(seconds))
    if total < 60:
        amount = f"{total} с"
    elif total < 3600:
        amount = f"{total // 60} мин"
    elif total < 86400:
        hours, minutes = divmod(total // 60, 60)
        amount = f"{hours} ч" + (f" {minutes} мин" if minutes else "")
    else:
        days, rest = divmod(total, 86400)
        hours = rest // 3600
        amount = f"{days} дн" + (f" {hours} ч" if hours else "")
    return f"через {amount}" if future else f"{amount} назад"


def _claims_with_time(payload) -> list:
    """Список (ключ, подпись, timestamp) для временны́х claim'ов."""
    if not isinstance(payload, dict):
        return []

    result = []
    for key, value in payload.items():
        timestamp = _to_timestamp(value)
        if timestamp is None:
            continue
        if key in TIME_CLAIMS:
            title = TIME_CLAIMS[key]
        elif key.endswith(("_at", "_time")):
            title = key
        else:
            continue
        result.append((key, title, timestamp))
    return result


def _token_state(payload):
    """Текст статуса срока действия токена и ключ цвета ('ok', 'error', ...)."""
    if not isinstance(payload, dict):
        return "Срок действия определить не удалось", "muted"

    now = datetime.now().timestamp()
    exp = _to_timestamp(payload.get("exp"))
    nbf = _to_timestamp(payload.get("nbf"))

    if exp is not None and now >= exp:
        return f"Токен истёк: {_human_delta(exp - now)}", "error"
    if nbf is not None and now < nbf:
        return (
            f"Токен ещё не действует: начнёт действовать {_human_delta(nbf - now)}",
            "warning",
        )
    if exp is not None:
        return (
            f"Токен действителен, истекает {_human_delta(exp - now)}",
            "ok",
        )
    return "Срок действия не указан (нет claim exp)", "muted"


def build_time_report(payload) -> str:
    """Текст вкладки «Сроки»: даты и относительное время."""
    claims = _claims_with_time(payload)
    if not claims:
        return "В токене нет стандартных временны́х claim (iat, nbf, exp)."

    now = datetime.now().timestamp()
    lines = [f"Сейчас: {_format_timestamp(now)}", ""]
    for key, title, timestamp in claims:
        lines.append(
            f"{title} ({key}):\n"
            f"    {_format_timestamp(timestamp)} — {_human_delta(timestamp - now)}"
        )

    status, _ = _token_state(payload)
    lines.extend(["", f"Итог: {status}"])
    return "\n".join(lines)


# ---------- главное окно ----------

class JwtDecoderWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Декодер JWT")
        self.resize(760, 700)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        layout.addWidget(QLabel("JWT-токен:"))

        self.input_edit = QPlainTextEdit()
        self.input_edit.setPlaceholderText(
            "Вставьте токен (можно вместе с префиксом Bearer)…"
        )
        self.input_edit.setFixedHeight(100)
        layout.addWidget(self.input_edit)

        buttons = QHBoxLayout()

        self.decode_btn = QPushButton("Разобрать")
        self.decode_btn.setStyleSheet(accent_button_style())
        self.decode_btn.clicked.connect(self.decode)
        buttons.addWidget(self.decode_btn)

        self.paste_btn = QPushButton("Вставить из буфера")
        self.paste_btn.clicked.connect(self.paste_from_clipboard)
        buttons.addWidget(self.paste_btn)

        self.clear_btn = QPushButton("Очистить")
        self.clear_btn.clicked.connect(self.clear_all)
        buttons.addWidget(self.clear_btn)

        buttons.addStretch()
        layout.addLayout(buttons)

        self.status_label = QLabel("Токен не разобран")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        self._status_text = "Токен не разобран"
        self._status_kind = "muted"
        self._refresh_status()
        layout.addWidget(self.status_label)

        self.tabs = QTabWidget()
        self.header_view = self._make_view("Здесь появится заголовок токена…")
        self.payload_view = self._make_view("Здесь появятся полезные данные…")
        self.time_view = self._make_view("Здесь появятся сроки действия…")
        self.signature_view = self._make_view("Здесь появится подпись…")

        self.tabs.addTab(self.header_view, "Заголовок")
        self.tabs.addTab(self.payload_view, "Данные")
        self.tabs.addTab(self.time_view, "Сроки")
        self.tabs.addTab(self.signature_view, "Подпись")
        self.tabs.setCurrentIndex(1)
        layout.addWidget(self.tabs, 1)

        self.copy_btn = QPushButton("Скопировать текущую вкладку")
        self.copy_btn.clicked.connect(self.copy_current_tab)
        layout.addWidget(self.copy_btn)

        add_theme_toggle(layout)

        # Цвет статуса пересчитывается при смене темы
        theme_changed.connect(self._refresh_status)

        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(seq), self)
            shortcut.activated.connect(self.decode)

    @staticmethod
    def _make_view(placeholder: str) -> QPlainTextEdit:
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlaceholderText(placeholder)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        return view

    def _set_status(self, text: str, kind: str):
        """Запоминает статус и его тип ('ok', 'error', ...), чтобы перекрасить
        подпись при смене темы."""
        self._status_text = text
        self._status_kind = kind
        self._refresh_status()

    def _refresh_status(self, *_):
        self.status_label.setText(self._status_text)
        self.status_label.setStyleSheet(
            f"color: {status_color(self._status_kind)}; font-weight: 600;"
        )

    def _clear_views(self):
        for view in (
            self.header_view,
            self.payload_view,
            self.time_view,
            self.signature_view,
        ):
            view.clear()

    def decode(self):
        raw = self.input_edit.toPlainText()
        if not raw.strip():
            self._clear_views()
            self._set_status("Вставьте JWT-токен", "muted")
            return

        try:
            data = decode_jwt(raw)
        except ValueError as exc:
            self._clear_views()
            self._set_status(f"Ошибка: {exc}", "error")
            return

        self.header_view.setPlainText(_pretty(data["header"], data["header_text"]))
        self.payload_view.setPlainText(_pretty(data["payload"], data["payload_text"]))
        self.time_view.setPlainText(build_time_report(data["payload"]))

        if data["signature"]:
            signature_text = (
                "Сегмент подписи (base64url):\n\n"
                f"{data['signature']}\n\n"
                "Подпись не проверяется: утилита только декодирует токен."
            )
        else:
            signature_text = (
                "Подпись отсутствует (токен без третьей части).\n\n"
                "Подпись не проверяется: утилита только декодирует токен."
            )
        self.signature_view.setPlainText(signature_text)

        warnings = []
        if data["header_error"]:
            warnings.append("заголовок не является JSON")
        if data["payload_error"]:
            warnings.append("данные не являются JSON")
        if not data["signature"]:
            warnings.append("нет подписи")

        status, color = _token_state(data["payload"])
        if warnings:
            status += " • " + ", ".join(warnings)
        self._set_status(status, color)

    def paste_from_clipboard(self):
        text = QApplication.clipboard().text().strip()
        if not text:
            self.statusBar().showMessage("Буфер обмена пуст", 3000)
            return
        self.input_edit.setPlainText(text)
        self.decode()

    def clear_all(self):
        self.input_edit.clear()
        self._clear_views()
        self._set_status("Токен не разобран", "muted")
        self.statusBar().clearMessage()

    def copy_current_tab(self):
        view = self.tabs.currentWidget()
        if not isinstance(view, QPlainTextEdit) or not view.toPlainText():
            self.statusBar().showMessage("На вкладке пока нет данных", 3000)
            return
        QApplication.clipboard().setText(view.toPlainText())
        self.statusBar().showMessage("Содержимое вкладки скопировано", 3000)


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    window = JwtDecoderWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
