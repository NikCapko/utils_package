#!/usr/bin/env python3
"""Скачивание файлов по нескольким ссылкам.

Ссылки задаются по одной на строку и скачиваются по порядку. Имя файла
берётся из Content-Disposition или из адреса; существующие файлы не
перезаписываются — к имени добавляется « (1)».

Папка сохранения, пауза между запросами и тайм-аут задаются в окне.
"""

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
    QPlainTextEdit,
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

# ---------- Окно ----------


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Скачивание по ссылкам")
        self.resize(720, 760)
        self.setAcceptDrops(True)

        self.worker: DownloadWorker | None = None
        self.last_dir: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)

        title = QLabel("Скачивание по ссылкам")
        title.setObjectName("title")
        layout.addWidget(title)

        hint = QLabel(
            "Ссылки — по одной на строку. Файлы сохраняются под именами из "
            "адресов; существующие не перезаписываются: к имени добавляется "
            "« (1)»."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addWidget(QLabel("Ссылки:"))
        self.links_edit = QPlainTextEdit()
        self.links_edit.setPlaceholderText(
            "https://example.com/files/photo_01.jpg\n"
            "https://example.com/files/photo_02.jpg"
        )
        self.links_edit.setMinimumHeight(130)
        self.links_edit.textChanged.connect(self._update_preview)
        layout.addWidget(self.links_edit)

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
        self.log.setMinimumHeight(120)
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

    def _links(self) -> list[str]:
        text = self.links_edit.toPlainText()
        return [line.strip() for line in text.splitlines() if line.strip()]

    @staticmethod
    def _is_link(url: str) -> bool:
        return url.lower().startswith(("http://", "https://"))

    def _update_preview(self, *_):
        links = self._links()
        if not links:
            self.preview_label.setText("Вставьте ссылки — по одной на строку")
        else:
            lines = [f"Ссылок: {len(links)}"]
            bad = sum(1 for url in links if not self._is_link(url))
            if bad:
                lines.append(f"⚠ Не похожи на http(s)-ссылки: {bad}")
            self.preview_label.setText("\n".join(lines))

        self.start_btn.setEnabled(self.worker is None and bool(links))

    def _update_controls(self):
        busy = self.worker is not None
        self.start_btn.setEnabled(not busy and bool(self._links()))
        self.stop_btn.setEnabled(busy)
        self.open_btn.setEnabled(self.last_dir is not None and not busy)
        self.links_edit.setEnabled(not busy)
        self.dir_edit.setEnabled(not busy)
        self.browse_btn.setEnabled(not busy)
        self.pause_spin.setEnabled(not busy)
        self.timeout_spin.setEnabled(not busy)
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

        links = self._links()
        if not links:
            QMessageBox.information(
                self, "Нет ссылок", "Вставьте хотя бы одну ссылку."
            )
            return
        bad = [url for url in links if not self._is_link(url)]
        if bad:
            QMessageBox.warning(
                self,
                "Неверные ссылки",
                "Ссылки должны начинаться с http:// или https://:\n\n"
                + "\n".join(bad[:5]),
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

        jobs = [(url, "") for url in links]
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
        self.log.append(f"▶ Скачивание по ссылкам: {len(jobs)}\n  папка: {directory}")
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

    # ---------- Drag-and-drop ссылок ----------

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls() or mime.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):
        mime = event.mimeData()
        lines: list[str] = []
        if mime.hasUrls():
            lines = [
                url.toString()
                for url in mime.urls()
                if url.scheme() in ("http", "https")
            ]
        if not lines and mime.hasText():
            lines = [line.strip() for line in mime.text().splitlines() if line.strip()]
        if not lines:
            event.ignore()
            return
        current = self.links_edit.toPlainText().strip()
        merged = "\n".join(([current] if current else []) + lines)
        self.links_edit.setPlainText(merged)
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
