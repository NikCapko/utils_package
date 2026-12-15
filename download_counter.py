#!/usr/bin/env python3
"""Скачивание файлов по одной ссылке со счётчиком.

Ссылка задаётся шаблоном, где счётчик обозначен ``{n}``::

    https://example.com/files/photo_{n}.jpg

Если ``{n}`` в ссылке нет, увеличивается последнее число в адресе
(``https://example.com/files/001.jpg`` → 002, 003, …).

Диапазон счётчика (с, по, шаг), количество ведущих нулей, папка
сохранения, пауза между запросами и тайм-аут задаются в окне.
"""

import re
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from _download import DownloadWorker, notify
from _styles import (
    accent_button_style,
    add_theme_toggle,
    apply_theme,
    button_done_style,
    button_idle_style,
)

# ---------- Константы ----------
COUNTER_TOKEN = "{n}"
BIG_JOB = 500

# Последняя группа цифр в ссылке — её и увеличиваем, если нет {n}.
_LAST_DIGITS = re.compile(r"(\d+)(?!.*\d)")


# ---------- Ссылка и счётчик ----------


def format_counter(value: int, padding: int, auto_width: int = 0) -> str:
    """Число счётчика с ведущими нулями (padding=0 — взять auto_width)."""
    width = padding or auto_width
    text = str(value)
    return text.zfill(width) if width > len(text) else text


def build_url(template: str, value: int, padding: int) -> str:
    """Подставляет значение счётчика в ссылку."""
    if COUNTER_TOKEN in template:
        return template.replace(COUNTER_TOKEN, format_counter(value, padding))
    match = _LAST_DIGITS.search(template)
    if match is None:
        return template
    return (
        template[: match.start()]
        + format_counter(value, padding, len(match.group(1)))
        + template[match.end() :]
    )


def has_counter(template: str) -> bool:
    """Есть ли в ссылке счётчик ({n} или число)."""
    return COUNTER_TOKEN in template or _LAST_DIGITS.search(template) is not None


# ---------- Окно ----------


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Скачивание по счётчику")
        self.resize(720, 740)
        self.setAcceptDrops(True)

        self.worker: DownloadWorker | None = None
        self.last_dir: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)

        title = QLabel("Скачивание по счётчику")
        title.setObjectName("title")
        layout.addWidget(title)

        hint = QLabel(
            "Счётчик в ссылке обозначается {n}: photo_{n}.jpg. Если {n} нет, "
            "увеличивается последнее число в адресе. Существующие файлы не "
            "перезаписываются: к имени добавляется « (1)»."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addWidget(QLabel("Ссылка:"))
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(
            "https://example.com/files/photo_{n}.jpg"
        )
        self.url_edit.textChanged.connect(self._update_preview)
        layout.addWidget(self.url_edit)

        # --- счётчик ---
        counter_row = QHBoxLayout()
        counter_row.addWidget(QLabel("Счётчик с"))
        self.start_spin = self._spin(0, 999999999, 1, "начальное значение")
        counter_row.addWidget(self.start_spin)
        counter_row.addWidget(QLabel("по"))
        self.end_spin = self._spin(0, 999999999, 10, "конечное значение")
        counter_row.addWidget(self.end_spin)
        counter_row.addWidget(QLabel("шаг"))
        self.step_spin = self._spin(1, 100000, 1, "приращение счётчика")
        counter_row.addWidget(self.step_spin)
        counter_row.addWidget(QLabel("нулей"))
        self.padding_spin = self._spin(0, 12, 0, "ведущие нули, 0 — как в ссылке")
        counter_row.addWidget(self.padding_spin)
        counter_row.addStretch(1)
        layout.addLayout(counter_row)

        # --- папка ---
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Папка:"))
        self.dir_edit = QLineEdit(str(self._default_dir()))
        self.dir_edit.setPlaceholderText("папка для сохранения")
        dir_row.addWidget(self.dir_edit, 1)
        self.browse_btn = QPushButton("Обзор…")
        self.browse_btn.clicked.connect(self.choose_dir)
        dir_row.addWidget(self.browse_btn)
        layout.addLayout(dir_row)

        # --- запросы ---
        net_row = QHBoxLayout()
        net_row.addWidget(QLabel("Пауза, мс"))
        self.pause_spin = self._spin(0, 60000, 200, "пауза между файлами")
        net_row.addWidget(self.pause_spin)
        net_row.addWidget(QLabel("Тайм-аут, с"))
        self.timeout_spin = self._spin(1, 600, 30, "ожидание ответа сервера")
        net_row.addWidget(self.timeout_spin)
        net_row.addStretch(1)
        layout.addLayout(net_row)

        self.preview_label = QLabel()
        self.preview_label.setObjectName("hint")
        self.preview_label.setWordWrap(True)
        layout.addWidget(self.preview_label)

        self.progress = QProgressBar()
        self.progress.setFormat("%v из %m")
        self.progress.hide()
        layout.addWidget(self.progress)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Здесь появится журнал скачивания…")
        self.log.setMinimumHeight(110)
        layout.addWidget(self.log)

        self.start_btn = QPushButton("Скачать")
        self.start_btn.setStyleSheet(accent_button_style())
        self.start_btn.clicked.connect(self.start_download)
        layout.addWidget(self.start_btn)

        buttons_row = QHBoxLayout()
        self.stop_btn = QPushButton("Стоп")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_download)
        buttons_row.addWidget(self.stop_btn)
        self.open_btn = QPushButton("Открыть папку с результатом")
        self.open_btn.setStyleSheet(button_idle_style())
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_result_dir)
        buttons_row.addWidget(self.open_btn, 1)
        layout.addLayout(buttons_row)

        add_theme_toggle(layout)

        for spin in (
            self.start_spin,
            self.end_spin,
            self.step_spin,
            self.padding_spin,
        ):
            spin.valueChanged.connect(self._update_preview)

        self._update_preview()

        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.start_download)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self.start_download)

    # ---------- Вспомогательное ----------

    @staticmethod
    def _default_dir() -> Path:
        return Path.home() / "Downloads"

    @staticmethod
    def _spin(minimum: int, maximum: int, value: int, tip: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setToolTip(tip)
        spin.setMaximumWidth(110)
        return spin

    def _url(self) -> str:
        return self.url_edit.text().strip()

    def _counter_values(self) -> int:
        start = self.start_spin.value()
        end = self.end_spin.value()
        step = max(1, self.step_spin.value())
        if end < start:
            return 0
        return (end - start) // step + 1

    def _update_preview(self, *_):
        url = self._url()
        values = self._counter_values()

        if not url:
            self.preview_label.setText("Укажите ссылку и диапазон счётчика")
        elif values == 0:
            self.preview_label.setText("Конец счётчика меньше начала")
        else:
            lines = [f"Файлов к скачиванию: {values}"]
            padding = self.padding_spin.value()
            first = build_url(url, self.start_spin.value(), padding)
            last = build_url(url, self.end_spin.value(), padding)
            if first != last:
                lines.append(f"От {first}")
                lines.append(f"до {last}")
            if not has_counter(url):
                lines.append(
                    "⚠ В ссылке нет счётчика — добавьте {n} или число в адрес"
                )
            self.preview_label.setText("\n".join(lines))

        self.start_btn.setEnabled(self.worker is None and bool(url))

    def _update_controls(self):
        busy = self.worker is not None
        self.start_btn.setEnabled(not busy and bool(self._url()))
        self.stop_btn.setEnabled(busy)
        self.open_btn.setEnabled(self.last_dir is not None and not busy)
        self.url_edit.setEnabled(not busy)
        self.dir_edit.setEnabled(not busy)
        self.browse_btn.setEnabled(not busy)
        for widget in (
            self.start_spin,
            self.end_spin,
            self.step_spin,
            self.padding_spin,
            self.pause_spin,
            self.timeout_spin,
        ):
            widget.setEnabled(not busy)
        if not busy:
            self._update_preview()

    def choose_dir(self):
        start = self.dir_edit.text().strip() or str(self._default_dir())
        directory = QFileDialog.getExistingDirectory(
            self, "Папка для сохранения", start
        )
        if directory:
            self.dir_edit.setText(directory)

    # ---------- Запуск ----------

    def start_download(self):
        if self.worker is not None:
            return

        url = self._url()
        if not url:
            QMessageBox.information(
                self, "Нет ссылки", "Укажите ссылку со счётчиком."
            )
            return
        if not url.lower().startswith(("http://", "https://")):
            QMessageBox.warning(
                self,
                "Неверная ссылка",
                "Ссылка должна начинаться с http:// или https://.",
            )
            return
        if not has_counter(url):
            QMessageBox.warning(
                self,
                "Счётчик не найден",
                "В ссылке нет счётчика. Добавьте {n} или число, "
                "которое нужно увеличивать:\n\nexample.com/photo_{n}.jpg",
            )
            return

        values = self._counter_values()
        if values == 0:
            QMessageBox.warning(
                self,
                "Неверный счётчик",
                "Конечное значение счётчика меньше начального.",
            )
            return

        directory = Path(
            self.dir_edit.text().strip() or self._default_dir()
        ).expanduser()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(
                self, "Ошибка", f"Не удалось создать папку:\n{exc}"
            )
            return
        if not directory.is_dir():
            QMessageBox.critical(self, "Ошибка", f"Это не папка:\n{directory}")
            return

        if values > BIG_JOB:
            answer = QMessageBox.question(
                self,
                "Много файлов",
                f"Будет скачано файлов: {values}.\nПродолжить?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        padding = self.padding_spin.value()
        jobs = [
            (
                build_url(url, value, padding),
                f"file_{format_counter(value, padding)}",
            )
            for value in range(
                self.start_spin.value(),
                self.end_spin.value() + 1,
                max(1, self.step_spin.value()),
            )
        ]

        worker = DownloadWorker(
            jobs,
            directory,
            self.timeout_spin.value(),
            self.pause_spin.value(),
        )
        worker.log_line.connect(self.log.append)
        worker.progress.connect(self._on_progress)
        worker.finished_ok.connect(self._on_finished)
        worker.finished.connect(lambda: self._on_worker_stopped(worker))
        self.worker = worker

        self.last_dir = directory
        self.log.clear()
        self.log.append(f"▶ Скачивание файлов: {len(jobs)}\n  папка: {directory}")
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.progress.show()
        self._update_controls()
        worker.start()

    def stop_download(self):
        if self.worker is None:
            return
        self.worker.cancel()
        self.stop_btn.setEnabled(False)
        self.log.append("⏹ Останавливаю…")

    # ---------- Слоты ----------

    def _on_progress(self, done: int, total: int):
        self.progress.setRange(0, total)
        self.progress.setValue(done)

    def _on_finished(self, ok: int, failed: int, total: int, cancelled: bool):
        self.progress.hide()
        prefix = "⏹ Остановлено" if cancelled else "✅ Готово"
        self.log.append(
            f"\n{prefix}: успешно {ok}, с ошибками {failed}, всего {total}"
        )
        if ok:
            self._set_open_button_done()
        if failed and not cancelled:
            QMessageBox.warning(
                self,
                "Завершено с ошибками",
                f"Скачано файлов: {ok}\nНе удалось: {failed}\n\n"
                "Подробности — в журнале.",
            )
        if not cancelled:
            notify("Загрузка завершена", f"Файлов: {ok}, ошибок: {failed}")

    def _on_worker_stopped(self, worker: DownloadWorker):
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()
        self._update_controls()

    # ---------- Кнопка «Открыть папку» ----------

    def _set_open_button_done(self):
        self.open_btn.setEnabled(True)
        self.open_btn.setStyleSheet(button_done_style())

    def open_result_dir(self):
        if self.last_dir and self.last_dir.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_dir)))

    # ---------- Drag-and-drop ссылки ----------

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls() or mime.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):
        mime = event.mimeData()
        url = ""
        if mime.hasUrls():
            for item in mime.urls():
                if item.scheme() in ("http", "https"):
                    url = item.toString()
                    break
        if not url and mime.hasText():
            for line in mime.text().splitlines():
                if line.strip():
                    url = line.strip()
                    break
        if not url:
            event.ignore()
            return
        self.url_edit.setText(url)
        event.acceptProposedAction()

    def closeEvent(self, event):
        if self.worker is not None:
            QMessageBox.information(
                self,
                "Идёт скачивание",
                "Дождитесь завершения или нажмите «Стоп».",
            )
            event.ignore()
            return
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
