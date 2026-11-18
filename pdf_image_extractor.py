#!/usr/bin/env python3
import hashlib
import os
import sys
from collections import deque
from pathlib import Path

import fitz  # PyMuPDF
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# ---------- Константы ----------
MIN_FILE_SIZE = 1024 * 100 # 100 КБ — минимальный размер сохраняемого файла

# Цвета кнопки "Открыть папку"
BTN_IDLE_BG = "#2d2d30"
BTN_DONE_BG = "#0e639c"
BTN_IDLE_HOVER = "#3a3a3f"
BTN_DONE_HOVER = "#1177bb"
BTN_IDLE_PRESSED = "#252526"
BTN_DONE_PRESSED = "#0b4f7d"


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
QTextEdit {{
    background-color: #1b1b1b;
    border: 1px solid #3a3a3a;
    border-radius: 6px;
    padding: 6px;
    color: #c8c8c8;
    selection-background-color: #264f78;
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
    padding: 6px 8px;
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
QCheckBox {{
    background: transparent;
    color: #c8c8c8;
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid #4f4f57;
    border-radius: 3px;
    background: #1b1b1b;
}}
QCheckBox::indicator:checked {{
    background: #3b82f6;
    border-color: #3b82f6;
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
"""


# ---------- Статусы заданий ----------
STATUS_PENDING = "⏳ ожидает"
STATUS_RUNNING = "▶ в работе"
STATUS_DONE = "✅ готово"
STATUS_FAILED = "❌ ошибка"


class ExtractWorker(QThread):
    """Извлекает изображения из одного PDF."""

    progress = Signal(str)
    finished_ok = Signal(int, int, int, str)  # (saved, skipped, duplicates, output_dir)
    failed = Signal(str)

    def __init__(
        self, pdf_path: str, min_size: int = MIN_FILE_SIZE, dedup_enabled: bool = True
    ):
        super().__init__()
        self.pdf_path = pdf_path
        self.min_size = min_size
        self.dedup_enabled = dedup_enabled

    def _save_unique(
        self, output_dir: Path, filename: str, data: bytes, seen_hashes: set
    ) -> str:
        if len(data) < self.min_size:
            self.progress.emit(
                f"⏭ пропущен {filename} ({len(data)} Б < {self.min_size} Б)"
            )
            return "skipped"

        if self.dedup_enabled:
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen_hashes:
                self.progress.emit(f"♻ дубликат {filename}")
                return "duplicate"
            seen_hashes.add(digest)

        (output_dir / filename).write_bytes(data)
        self.progress.emit(f"✔ {filename} ({len(data) // 1024} КБ)")
        return "saved"

    def run(self):
        try:
            pdf_path = Path(self.pdf_path).resolve()
            base_name = pdf_path.stem
            output_dir = pdf_path.parent / f"{base_name}_images"
            output_dir.mkdir(exist_ok=True)

            doc = fitz.open(str(pdf_path))
            saved = skipped = duplicates = 0
            seen_hashes: set = set()
            seen_xrefs: set = set()

            for page_num in range(len(doc)):
                page = doc[page_num]

                for img in page.get_images(full=True):
                    xref = img[0]
                    smask = img[1]
                    if xref in seen_xrefs:
                        continue
                    seen_xrefs.add(xref)

                    base = doc.extract_image(xref)
                    data, ext = base["image"], base["ext"]

                    if smask:
                        try:
                            pix = fitz.Pixmap(doc, xref)
                            if pix.n > 4 or pix.alpha:
                                pix = fitz.Pixmap(fitz.csRGB, pix)
                            mask = fitz.Pixmap(doc, smask)
                            if mask.n != 1:
                                mask = fitz.Pixmap(fitz.csGRAY, mask)
                            pix = fitz.Pixmap(pix, mask)
                            data, ext = pix.tobytes("png"), "png"
                        except Exception:
                            pass

                    filename = f"{base_name}_page{page_num + 1}_img{xref}.{ext}"
                    result = self._save_unique(output_dir, filename, data, seen_hashes)
                    if result == "saved":
                        saved += 1
                    elif result == "skipped":
                        skipped += 1
                    else:
                        duplicates += 1

                try:
                    page_dict = page.get_text("dict")
                    for block in page_dict.get("blocks", []):
                        if block.get("type") == 1 and "image" in block:
                            image_bytes = block["image"]
                            ext = block.get("ext") or "png"
                            filename = (
                                f"{base_name}_page{page_num + 1}_block{block['number']}.{ext}"
                            )
                            result = self._save_unique(
                                output_dir, filename, image_bytes, seen_hashes
                            )
                            if result == "saved":
                                saved += 1
                            elif result == "skipped":
                                skipped += 1
                            else:
                                duplicates += 1
                except Exception:
                    pass

            doc.close()
            self.finished_ok.emit(saved, skipped, duplicates, str(output_dir))

        except Exception as e:
            self.failed.emit(str(e))


class DropZone(QWidget):
    """Принимает drag-and-drop PDF-файлов (можно несколько) или клик для выбора."""

    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumHeight(120)

        layout = QVBoxLayout(self)
        self.label = QLabel(
            "Перетащите PDF-файлы сюда (можно несколько)\n\nили нажмите, чтобы выбрать"
        )
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)

    def mousePressEvent(self, event):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите PDF-файлы", "", "PDF-файлы (*.pdf)"
        )
        if paths:
            self.filesDropped.emit(paths)

    def _pdf_paths(self, event) -> list:
        result = []
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                p = u.toLocalFile()
                if p.lower().endswith(".pdf"):
                    result.append(p)
        return result

    def dragEnterEvent(self, event: QDragEnterEvent):
        if self._pdf_paths(event):
            event.acceptProposedAction()
            self.setProperty("dragActive", True)
            self.style().unpolish(self)
            self.style().polish(self)
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.setProperty("dragActive", False)
        self.style().unpolish(self)
        self.style().polish(self)

    def dropEvent(self, event: QDropEvent):
        self.setProperty("dragActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
        paths = self._pdf_paths(event)
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PDF Image Extractor")
        self.resize(620, 700)

        # Очередь: храним пути, а не QListWidgetItem —
        # так проще управлять статусами и порядком.
        self.queue: deque[str] = deque()
        self.current_worker: ExtractWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Зона drag-and-drop
        self.drop_zone = DropZone()
        self.drop_zone.filesDropped.connect(self.enqueue_files)
        layout.addWidget(self.drop_zone)

        # Чекбоксы
        self.skip_small_cb = QCheckBox(
            f"Пропускать файлы меньше {MIN_FILE_SIZE} Б (1 КБ)"
        )
        self.skip_small_cb.setChecked(True)
        layout.addWidget(self.skip_small_cb)

        self.dedup_cb = QCheckBox("Пропускать дубликаты изображений")
        self.dedup_cb.setChecked(True)
        layout.addWidget(self.dedup_cb)

        # Очередь
        queue_label = QLabel("Очередь обработки:")
        layout.addWidget(queue_label)

        self.queue_list = QListWidget()
        self.queue_list.setSelectionMode(QAbstractItemView.NoSelection)
        self.queue_list.setMinimumHeight(140)
        layout.addWidget(self.queue_list)

        # Кнопки управления очередью
        queue_buttons = QHBoxLayout()
        self.clear_btn = QPushButton("Очистить очередь")
        self.clear_btn.clicked.connect(self.clear_queue)
        queue_buttons.addWidget(self.clear_btn)

        self.remove_btn = QPushButton("Удалить выбранное")
        self.remove_btn.clicked.connect(self.remove_selected)
        queue_buttons.addWidget(self.remove_btn)

        layout.addLayout(queue_buttons)

        # Лог
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Здесь появится лог извлечения...")
        layout.addWidget(self.log)

        # Кнопка "Открыть папку"
        self.open_btn = QPushButton("Открыть папку с результатом")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_output_dir)
        layout.addWidget(self.open_btn)

        self.last_output_dir = None
        self._set_button_idle()

    # ---------- Управление кнопкой ----------

    def _set_button_idle(self):
        self.open_btn.setStyleSheet(f"""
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
        """)

    def _set_button_done(self):
        self.open_btn.setStyleSheet(f"""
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
        """)

    # ---------- Работа с очередью ----------

    def enqueue_files(self, paths: list[str]):
        """Добавляет файлы в очередь (с пропуском уже добавленных и дубликатов путей)."""
        added = 0
        for p in paths:
            resolved = str(Path(p).resolve())
            if resolved in self.queue:
                self.log.append(f"↩ уже в очереди: {Path(p).name}")
                continue
            if not os.path.isfile(resolved):
                self.log.append(f"⚠ файл не найден: {p}")
                continue
            self.queue.append(resolved)
            item = QListWidgetItem(f"{STATUS_PENDING}  {Path(resolved).name}")
            item.setData(Qt.UserRole, resolved)
            item.setToolTip(resolved)
            self.queue_list.addItem(item)
            added += 1

        if added:
            self.log.append(f"➕ добавлено в очередь: {added}")

        # Если ничего не выполняется — запускаем очередь
        if self.current_worker is None and self.queue:
            self._process_next()

    def clear_queue(self):
        """Очищает ожидающие задания (текущее — не трогаем)."""
        # Удаляем только не текущие
        current = self.queue[0] if self.queue else None
        self.queue.clear()
        # Перестраиваем список
        self.queue_list.clear()
        if current and self.current_worker is not None:
            self.queue.append(current)
            item = QListWidgetItem(f"{STATUS_RUNNING}  {Path(current).name}")
            item.setData(Qt.UserRole, current)
            item.setToolTip(current)
            self.queue_list.addItem(item)

    def remove_selected(self):
        """Удаляет выбранные задания (кроме выполняющегося)."""
        for item in self.queue_list.selectedItems():
            path = item.data(Qt.UserRole)
            if self.current_worker is not None and self.queue and path == self.queue[0]:
                continue  # текущее задание не удаляем
            try:
                self.queue.remove(path)
            except ValueError:
                pass
            self.queue_list.takeItem(self.queue_list.row(item))

    def _update_item_status(self, path: str, status: str):
        for i in range(self.queue_list.count()):
            item = self.queue_list.item(i)
            if item.data(Qt.UserRole) == path:
                item.setText(f"{status}  {Path(path).name}")
                return

    def _process_next(self):
        if not self.queue:
            self.current_worker = None
            # Очередь пуста — если последний результат был успешным, кнопка уже в done-состоянии
            return

        pdf_path = self.queue[0]
        self._update_item_status(pdf_path, STATUS_RUNNING)
        self.log.append(f"\n▶ Начало: {Path(pdf_path).name}")

        min_size = MIN_FILE_SIZE if self.skip_small_cb.isChecked() else 0
        worker = ExtractWorker(
            pdf_path,
            min_size=min_size,
            dedup_enabled=self.dedup_cb.isChecked(),
        )
        worker.progress.connect(lambda s: self.log.append(s))
        worker.finished_ok.connect(self._on_item_finished)
        worker.failed.connect(self._on_item_failed)
        self.current_worker = worker
        worker.start()

    def _on_item_finished(
        self, saved: int, skipped: int, duplicates: int, output_dir: str
    ):
        if not self.queue:
            return
        pdf_path = self.queue.popleft()
        self._remove_item_by_path(pdf_path)

        self.last_output_dir = output_dir
        self.open_btn.setEnabled(True)
        self._set_button_done()

        self.log.append(
            f"✅ Готово: {Path(pdf_path).name} — сохранено: {saved}, "
            f"пропущено (мелкие): {skipped}, дубликатов: {duplicates}.\n"
            f"📁 {output_dir}"
        )

        self.current_worker = None
        self._process_next()

    def _on_item_failed(self, msg: str):
        if not self.queue:
            return
        pdf_path = self.queue.popleft()
        self._update_item_status(pdf_path, STATUS_FAILED)
        # Оставляем в списке как ошибочное, но из очереди убираем
        # (можно оставить для наглядности — но тогда нужно отдельно хранить)
        self._remove_item_by_path(pdf_path)

        self.log.append(f"❌ Ошибка: {Path(pdf_path).name} — {msg}")

        self.current_worker = None
        # При ошибке кнопку не делаем «готовой», но продолжаем очередь
        self._process_next()

    def _remove_item_by_path(self, path: str):
        for i in range(self.queue_list.count()):
            item = self.queue_list.item(i)
            if item.data(Qt.UserRole) == path:
                self.queue_list.takeItem(i)
                return

    # ---------- Открытие папки ----------

    def open_output_dir(self):
        if self.last_output_dir and os.path.isdir(self.last_output_dir):
            if sys.platform.startswith("win"):
                os.startfile(self.last_output_dir)  # type: ignore
            elif sys.platform == "darwin":
                os.system(f'open "{self.last_output_dir}"')
            else:
                os.system(f'xdg-open "{self.last_output_dir}"')


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLE)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
