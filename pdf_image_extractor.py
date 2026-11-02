#!/usr/bin/env python3
import hashlib
import os
import sys
from pathlib import Path

import fitz  # PyMuPDF
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# ---------- Константы ----------
MIN_FILE_SIZE = 1024 * 100  # 100 КБ — минимальный размер сохраняемого файла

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


class ExtractWorker(QThread):
    """Фоновый поток извлечения изображений."""

    progress = Signal(str)
    finished_ok = Signal(
        int, int, int, str
    )  # (сохранено, пропущено, дубликатов, папка)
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
    """Виджет, принимающий drag-and-drop PDF-файла."""

    fileDropped = Signal(str)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)

        layout = QVBoxLayout(self)
        self.label = QLabel("Перетащите PDF-файл сюда\n\nили нажмите, чтобы выбрать")
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)

    def mousePressEvent(self, event):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите PDF", "", "PDF-файлы (*.pdf)"
        )
        if path:
            self.fileDropped.emit(path)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(u.toLocalFile().lower().endswith(".pdf") for u in urls):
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
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith(".pdf"):
                self.fileDropped.emit(path)
                break


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PDF Image Extractor")
        self.resize(520, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.drop_zone = DropZone()
        self.drop_zone.fileDropped.connect(self.start_extraction)
        layout.addWidget(self.drop_zone)

        self.skip_small_cb = QCheckBox(
            f"Пропускать файлы меньше {MIN_FILE_SIZE} Б (100 КБ)"
        )
        self.skip_small_cb.setChecked(True)
        layout.addWidget(self.skip_small_cb)

        self.dedup_cb = QCheckBox("Пропускать дубликаты изображений")
        self.dedup_cb.setChecked(True)
        layout.addWidget(self.dedup_cb)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Здесь появится лог извлечения...")
        layout.addWidget(self.log)

        self.open_btn = QPushButton("Открыть папку с результатом")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_output_dir)
        layout.addWidget(self.open_btn)

        self.last_output_dir = None
        # Устанавливаем стартовое состояние кнопки — idle
        self._set_button_idle()

    # ---------- Управление цветом кнопки ----------

    def _set_button_idle(self):
        """Стартовый/сброшенный вид: #2d2d30."""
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
        """После успешного завершения: #0e639c."""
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

    # ---------- Логика ----------

    def start_extraction(self, pdf_path: str):
        self.log.clear()
        self.log.append(f"📄 Файл: {pdf_path}")
        self.open_btn.setEnabled(False)
        self.last_output_dir = None
        # Новый запуск — кнопка возвращается к стартовому цвету
        self._set_button_idle()

        min_size = MIN_FILE_SIZE if self.skip_small_cb.isChecked() else 0
        self.worker = ExtractWorker(
            pdf_path,
            min_size=min_size,
            dedup_enabled=self.dedup_cb.isChecked(),
        )
        self.worker.progress.connect(lambda s: self.log.append(s))
        self.worker.finished_ok.connect(self.on_finished)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def on_finished(self, saved: int, skipped: int, duplicates: int, output_dir: str):
        self.last_output_dir = output_dir
        self.open_btn.setEnabled(True)
        # Успешное завершение — кнопка становится #0e639c
        self._set_button_done()

        if saved == 0 and skipped == 0 and duplicates == 0:
            self.log.append("\n⚠ Изображений не найдено.")
        else:
            self.log.append(
                f"\n✅ Готово! Сохранено: {saved}, "
                f"пропущено (мелкие): {skipped}, дубликатов: {duplicates}."
            )
        self.log.append(f"📁 Папка: {output_dir}")

    def on_failed(self, msg: str):
        self.log.append(f"\n❌ Ошибка: {msg}")
        # При ошибке кнопку оставляем в стартовом цвете и неактивной
        self._set_button_idle()
        self.open_btn.setEnabled(False)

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
