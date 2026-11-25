#!/usr/bin/env python3
"""Сборка PDF из изображений.

Повторяет логику скриптов Nautilus:
  * «Join Images to Pdf»  — объединение изображений через ImageMagick;
  * «Compress pdf»        — сжатие через Ghostscript (/ebook, 150 dpi);
  * «Resize pdf to A4»    — подгонка страниц под A4.

Подгонка под A4 сделана через PyMuPDF: Ghostscript при -dPDFFitPage
поворачивает альбомные страницы, а PyMuPDF сохраняет ориентацию и
масштабирует содержимое без потери качества.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QImageReader,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# ---------- Константы ----------
IMAGE_EXTS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".gif",
    ".heic",
    ".avif",
}
IMAGE_FILTER = (
    "Изображения (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.gif *.heic *.avif)"
    ";;Все файлы (*)"
)

MODE_NONE = "none"
MODE_COMPRESS = "compress"
MODE_A4 = "a4"

A4_PORTRAIT = (595.0, 842.0)
A4_LANDSCAPE = (842.0, 595.0)

THUMB_HEIGHT = 44

BTN_IDLE_BG = "#2d2d30"
BTN_DONE_BG = "#0e639c"
BTN_IDLE_HOVER = "#3a3a3f"
BTN_DONE_HOVER = "#1177bb"
BTN_IDLE_PRESSED = "#252526"
BTN_DONE_PRESSED = "#0b4f7d"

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
    height: 10px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: #3b82f6;
    border-radius: 4px;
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


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            if unit == "Б":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{num} Б"


def make_thumbnail(path: str) -> QIcon:
    """Иконка-миниатюра без загрузки полноразмерного изображения."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() > 0 and size.height() > 0:
        if size.width() > THUMB_HEIGHT or size.height() > THUMB_HEIGHT:
            size = size.scaled(THUMB_HEIGHT, THUMB_HEIGHT, Qt.KeepAspectRatio)
        reader.setScaledSize(size)
        image = reader.read()
        if not image.isNull():
            return QIcon(QPixmap.fromImage(image))
    pix = QPixmap(path)
    if pix.isNull():
        return QIcon()
    if pix.height() > THUMB_HEIGHT:
        pix = pix.scaledToHeight(THUMB_HEIGHT, Qt.SmoothTransformation)
    return QIcon(pix)


# ---------- Обработка ----------


def join_with_convert(images: list[str], output: Path) -> tuple[bool, str]:
    """Объединение изображений так же, как в скрипте «Join Images to Pdf»."""
    exe = shutil.which("convert") or shutil.which("magick")
    if not exe:
        return False, "ImageMagick (convert/magick) не найден"

    cmd = [exe, *images, "-auto-orient", str(output)]
    try:
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    except OSError as e:
        return False, str(e)

    if proc.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = lines[-1] if lines else f"код возврата {proc.returncode}"
        return False, detail
    return True, ""


def join_with_pymupdf(images: list[str], output: Path, log) -> None:
    """Запасной вариант, если ImageMagick не справился."""
    import pymupdf
    from PIL import Image, ImageOps

    doc = pymupdf.open()
    try:
        with tempfile.TemporaryDirectory(prefix="img2pdf_pages_") as tmp:
            tmpdir = Path(tmp)
            for num, path in enumerate(images, 1):
                log(f"  • {num}/{len(images)}: {Path(path).name}")
                prepared = tmpdir / f"page_{num}.jpg"
                with Image.open(path) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode in ("RGBA", "LA") or (
                        im.mode == "P" and "transparency" in im.info
                    ):
                        rgba = im.convert("RGBA")
                        im = Image.new("RGB", rgba.size, "white")
                        im.paste(rgba, mask=rgba.getchannel("A"))
                    elif im.mode != "RGB":
                        im = im.convert("RGB")
                    im.save(prepared, "JPEG", quality=92)
                    width, height = im.size

                page = doc.new_page(width=width, height=height)
                page.insert_image(page.rect, filename=str(prepared))

        doc.save(str(output), garbage=3, deflate=True)
    finally:
        doc.close()


def run_ghostscript(src: Path, dst: Path, compress: bool) -> None:
    """Применяет к PDF команду Ghostscript из соответствующего скрипта."""
    exe = shutil.which("gs")
    if not exe:
        raise RuntimeError("Ghostscript (gs) не найден")

    if compress:
        # nautilus_scripts/Compress pdf
        cmd = [
            exe,
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.4",
            "-dPDFSETTINGS=/ebook",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            "-dDetectDuplicateImages",
            "-dCompressFonts=true",
            "-r150",
            f"-sOutputFile={dst}",
            str(src),
        ]
    else:
        # nautilus_scripts/Resize pdf to A4
        cmd = [
            exe,
            "-sDEVICE=pdfwrite",
            "-sPAPERSIZE=a4",
            "-dFIXEDMEDIA",
            "-dPDFFitPage",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            f"-sOutputFile={dst}",
            str(src),
        ]

    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        detail = lines[-1] if lines else f"код возврата {proc.returncode}"
        raise RuntimeError(f"Ghostscript: {detail}")


def resize_pdf_to_a4(src: Path, dst: Path, log) -> None:
    """Подгонка каждой страницы под A4 без поворота содержимого."""
    import pymupdf

    source = pymupdf.open(str(src))
    result = pymupdf.open()
    try:
        for num, page in enumerate(source, 1):
            width, height = page.rect.width, page.rect.height
            page_w, page_h = A4_LANDSCAPE if width > height else A4_PORTRAIT
            scale = min(page_w / width, page_h / height)
            fit_w, fit_h = width * scale, height * scale
            left = (page_w - fit_w) / 2
            top = (page_h - fit_h) / 2
            rect = pymupdf.Rect(left, top, left + fit_w, top + fit_h)
            target = result.new_page(width=page_w, height=page_h)
            target.show_pdf_page(rect, source, page.number)
            log(
                f"  • страница {num}: {int(width)}×{int(height)} → "
                f"{int(page_w)}×{int(page_h)} pt"
            )
        result.save(str(dst), garbage=3, deflate=True)
    finally:
        result.close()
        source.close()


def process_images(
    images: list[str],
    output_path: str,
    mode: str,
    log,
) -> Path:
    """Собирает PDF из изображений и применяет выбранную обработку."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="images2pdf_") as tmp:
        tmpdir = Path(tmp)
        joined = tmpdir / "joined.pdf"

        log(f"Объединение изображений: {len(images)}…")
        ok, error = join_with_convert(images, joined)
        if not ok:
            log(f"⚠ ImageMagick не справился: {error}")
            log("→ использую PyMuPDF")
            join_with_pymupdf(images, joined, log)

        if not joined.is_file() or joined.stat().st_size == 0:
            raise RuntimeError("не удалось создать PDF из изображений")

        source_size = joined.stat().st_size
        log(f"✔ PDF собран: {human_size(source_size)}")

        if mode == MODE_NONE:
            shutil.move(str(joined), str(output))
        elif mode == MODE_COMPRESS:
            log("Сжатие PDF (Ghostscript /ebook, 150 dpi)…")
            compressed = tmpdir / "compressed.pdf"
            run_ghostscript(joined, compressed, compress=True)
            new_size = compressed.stat().st_size
            if new_size < source_size:
                shutil.move(str(compressed), str(output))
                log(f"✔ Сжато: {human_size(source_size)} → {human_size(new_size)}")
            else:
                shutil.move(str(joined), str(output))
                log(
                    "⚠ Сжатие не дало выигрыша "
                    f"({human_size(new_size)}) — сохранён исходный вариант"
                )
        elif mode == MODE_A4:
            log("Подгонка страниц под A4…")
            resized = tmpdir / "a4.pdf"
            resize_pdf_to_a4(joined, resized, log)
            shutil.move(str(resized), str(output))
        else:
            raise RuntimeError(f"неизвестный режим обработки: {mode}")

    log(f"💾 Сохранено: {output} ({human_size(output.stat().st_size)})")
    return output


class BuildWorker(QThread):
    """Собирает PDF в фоне, чтобы окно не подвисало."""

    log_line = Signal(str)
    finished_ok = Signal(str, int)  # (путь, число изображений)
    failed = Signal(str)

    def __init__(self, images: list[str], output: str, mode: str):
        super().__init__()
        self.images = images
        self.output = output
        self.mode = mode

    def run(self):
        try:
            process_images(self.images, self.output, self.mode, self.log_line.emit)
            self.finished_ok.emit(self.output, len(self.images))
        except Exception as e:  # noqa: BLE001 — ошибку показываем пользователю
            self.failed.emit(str(e))


# ---------- Виджеты ----------


class DropZone(QWidget):
    """Принимает drag-and-drop изображений или клик для выбора файлов."""

    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMinimumHeight(110)

        layout = QVBoxLayout(self)
        self.label = QLabel(
            "Перетащите изображения сюда (можно несколько)\n\n"
            "или нажмите, чтобы выбрать"
        )
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)

    def mousePressEvent(self, event):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите изображения", "", IMAGE_FILTER
        )
        if paths:
            self.filesDropped.emit(paths)

    def _image_paths(self, event) -> list:
        result = []
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                path = url.toLocalFile()
                if path and Path(path).suffix.lower() in IMAGE_EXTS:
                    result.append(path)
        return result

    def dragEnterEvent(self, event: QDragEnterEvent):
        if self._image_paths(event):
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
        paths = self._image_paths(event)
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Изображения → PDF")
        self.resize(680, 800)

        self.worker: BuildWorker | None = None
        self.last_output: Path | None = None
        self._name_manual = False
        self._dir_manual = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.drop_zone = DropZone()
        self.drop_zone.filesDropped.connect(self.add_files)
        layout.addWidget(self.drop_zone)

        # --- имя файла ---
        name_row = QHBoxLayout()
        name_row.addWidget(self._field_label("Имя файла:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("например, скан_документа")
        self.name_edit.textEdited.connect(self._on_name_edited)
        self.name_edit.textChanged.connect(self._update_preview)
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(QLabel(".pdf"))
        layout.addLayout(name_row)

        # --- папка ---
        dir_row = QHBoxLayout()
        dir_row.addWidget(self._field_label("Папка:"))
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("папка для сохранения")
        self.dir_edit.textEdited.connect(self._on_dir_edited)
        self.dir_edit.textChanged.connect(self._update_preview)
        dir_row.addWidget(self.dir_edit, 1)
        self.browse_btn = QPushButton("Обзор…")
        self.browse_btn.clicked.connect(self.choose_dir)
        dir_row.addWidget(self.browse_btn)
        layout.addLayout(dir_row)

        self.preview_label = QLabel("Будет сохранено: —")
        self.preview_label.setObjectName("hint")
        self.preview_label.setWordWrap(True)
        layout.addWidget(self.preview_label)

        # --- опции ---
        layout.addWidget(QLabel("Обработка:"))
        self.mode_group = QButtonGroup(self)
        modes = [
            (MODE_NONE, "Без изменений"),
            (MODE_COMPRESS, "Сжать PDF (Ghostscript /ebook, 150 dpi)"),
            (MODE_A4, "Изменить размер на A4"),
        ]
        for mode_id, title in modes:
            radio = QRadioButton(title)
            radio.setProperty("mode", mode_id)
            self.mode_group.addButton(radio)
            layout.addWidget(radio)
            if mode_id == MODE_NONE:
                radio.setChecked(True)

        # --- список изображений ---
        self.count_label = QLabel("Изображения: 0")
        layout.addWidget(self.count_label)

        self.image_list = QListWidget()
        self.image_list.setIconSize(QSize(THUMB_HEIGHT, THUMB_HEIGHT))
        self.image_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.image_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.image_list.setDefaultDropAction(Qt.MoveAction)
        self.image_list.setMinimumHeight(150)
        layout.addWidget(self.image_list, 1)

        list_buttons = QHBoxLayout()
        self.add_btn = QPushButton("Добавить…")
        self.add_btn.clicked.connect(self.choose_files)
        self.remove_btn = QPushButton("Удалить")
        self.remove_btn.clicked.connect(self.remove_selected)
        self.up_btn = QPushButton("Выше")
        self.up_btn.clicked.connect(lambda: self.move_selected(-1))
        self.down_btn = QPushButton("Ниже")
        self.down_btn.clicked.connect(lambda: self.move_selected(1))
        self.clear_btn = QPushButton("Очистить")
        self.clear_btn.clicked.connect(self.clear_images)
        for btn in (
            self.add_btn,
            self.remove_btn,
            self.up_btn,
            self.down_btn,
            self.clear_btn,
        ):
            list_buttons.addWidget(btn)
        layout.addLayout(list_buttons)

        # --- прогресс и лог ---
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # «бегущая» полоса
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Здесь появится лог обработки…")
        self.log.setMinimumHeight(90)
        layout.addWidget(self.log)

        self.build_btn = QPushButton("Создать PDF")
        self.build_btn.setStyleSheet(ACCENT_BUTTON_STYLE)
        self.build_btn.clicked.connect(self.build_pdf)
        layout.addWidget(self.build_btn)

        self.open_btn = QPushButton("Открыть папку с результатом")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_output_dir)
        layout.addWidget(self.open_btn)

        self._set_open_button_idle()
        self._update_controls()

        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.choose_files)
        delete_shortcut = QShortcut(QKeySequence.Delete, self.image_list)
        delete_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        delete_shortcut.activated.connect(self.remove_selected)

    # ---------- Настройки вывода ----------

    @staticmethod
    def _field_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setFixedWidth(84)
        return label

    def _on_name_edited(self, _text: str):
        self._name_manual = True

    def _on_dir_edited(self, _text: str):
        self._dir_manual = True

    def _list_paths(self) -> list[str]:
        paths = []
        for i in range(self.image_list.count()):
            item = self.image_list.item(i)
            path = item.data(Qt.UserRole)
            if path:
                paths.append(path)
        return paths

    def output_path(self) -> Path | None:
        images = self._list_paths()
        directory = self.dir_edit.text().strip()
        if not directory:
            if not images:
                return None
            directory = str(Path(images[0]).parent)
        name = self.name_edit.text().strip()
        if not name:
            if not images:
                return None
            name = Path(images[0]).stem
        if name.lower().endswith(".pdf"):
            name = name[:-4]
        name = name.strip().replace("/", "_") or "document"
        return Path(directory).expanduser() / f"{name}.pdf"

    def _update_preview(self, *_):
        path = self.output_path()
        self.preview_label.setText(
            f"Будет сохранено: {path}" if path else "Будет сохранено: —"
        )

    def _update_controls(self):
        has_images = self.image_list.count() > 0
        busy = self.worker is not None
        self.build_btn.setEnabled(has_images and not busy)
        self.open_btn.setEnabled(self.last_output is not None and not busy)
        self.drop_zone.setEnabled(not busy)
        for widget in (
            self.name_edit,
            self.dir_edit,
            self.browse_btn,
            self.add_btn,
            self.remove_btn,
            self.up_btn,
            self.down_btn,
            self.clear_btn,
            self.image_list,
        ):
            widget.setEnabled(not busy)
        for button in self.mode_group.buttons():
            button.setEnabled(not busy)
        self.count_label.setText(f"Изображения: {self.image_list.count()}")
        self._update_preview()

    # ---------- Работа со списком ----------

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите изображения", "", IMAGE_FILTER
        )
        if paths:
            self.add_files(paths)

    def choose_dir(self):
        start = self.dir_edit.text().strip()
        if not start:
            images = self._list_paths()
            start = str(Path(images[0]).parent) if images else str(Path.home())
        directory = QFileDialog.getExistingDirectory(
            self, "Папка для сохранения", start
        )
        if directory:
            self.dir_edit.setText(directory)
            self._dir_manual = True

    def add_files(self, paths: list[str]):
        existing = set(self._list_paths())
        was_empty = self.image_list.count() == 0
        added = 0

        for raw in paths:
            path = str(Path(raw).resolve())
            if path in existing:
                self.log.append(f"↩ уже добавлено: {Path(path).name}")
                continue
            if not Path(path).is_file():
                self.log.append(f"⚠ файл не найден: {raw}")
                continue
            if Path(path).suffix.lower() not in IMAGE_EXTS:
                self.log.append(f"⚠ не изображение: {Path(path).name}")
                continue

            item = QListWidgetItem(make_thumbnail(path), Path(path).name)
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            item.setFlags(item.flags() | Qt.ItemIsDragEnabled)
            self.image_list.addItem(item)
            existing.add(path)
            added += 1

        if not added:
            self._update_controls()
            return

        self.log.append(f"➕ добавлено изображений: {added}")

        images = self._list_paths()
        if was_empty and images:
            if not self._name_manual:
                self.name_edit.setText(Path(images[0]).stem)
            if not self._dir_manual:
                self.dir_edit.setText(str(Path(images[0]).parent))

        self._update_controls()

    def remove_selected(self):
        rows = sorted(
            (self.image_list.row(item) for item in self.image_list.selectedItems()),
            reverse=True,
        )
        for row in rows:
            self.image_list.takeItem(row)
        if rows:
            self._update_controls()

    def clear_images(self):
        if not self.image_list.count():
            return
        answer = QMessageBox.question(
            self,
            "Очистить список",
            "Удалить все изображения из списка?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.image_list.clear()
            self._update_controls()

    def move_selected(self, direction: int):
        rows = sorted(
            self.image_list.row(item) for item in self.image_list.selectedItems()
        )
        if not rows:
            return
        if direction < 0:
            if rows[0] == 0:
                return
            for row in rows:
                item = self.image_list.takeItem(row)
                self.image_list.insertItem(row - 1, item)
                item.setSelected(True)
        else:
            if rows[-1] == self.image_list.count() - 1:
                return
            for row in reversed(rows):
                item = self.image_list.takeItem(row)
                self.image_list.insertItem(row + 1, item)
                item.setSelected(True)

    # ---------- Сборка PDF ----------

    def _selected_mode(self) -> str:
        button = self.mode_group.checkedButton()
        if button is None:
            return MODE_NONE
        return button.property("mode") or MODE_NONE

    def build_pdf(self):
        images = self._list_paths()
        if not images:
            QMessageBox.information(
                self, "Нет изображений", "Сначала добавьте изображения."
            )
            return

        output = self.output_path()
        if output is None:
            QMessageBox.warning(
                self, "Не задано имя", "Укажите имя файла и папку для сохранения."
            )
            return

        if output.exists():
            answer = QMessageBox.question(
                self,
                "Файл существует",
                f"Файл уже существует:\n{output}\n\nПерезаписать?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        try:
            output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось создать папку:\n{e}")
            return

        self.log.append(f"\n▶ Создание PDF: {output.name}")
        self.log.append(f"  режим: {self._mode_title(self._selected_mode())}")

        worker = BuildWorker(images, str(output), self._selected_mode())
        worker.log_line.connect(lambda s: self.log.append(s))
        worker.finished_ok.connect(self._on_finished)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(lambda: self._on_worker_stopped(worker))
        self.worker = worker
        self.progress.show()
        self._update_controls()
        worker.start()

    def _mode_title(self, mode: str) -> str:
        return {
            MODE_NONE: "без изменений",
            MODE_COMPRESS: "сжатие PDF",
            MODE_A4: "изменение размера на A4",
        }.get(mode, mode)

    def _on_finished(self, path: str, count: int):
        self.progress.hide()
        self.last_output = Path(path)
        self.log.append(
            f"✅ Готово: {Path(path).name} — изображений: {count}\n"
            f"📁 {Path(path).parent}"
        )
        self._set_open_button_done()
        self._notify("PDF создан", Path(path).name)

    def _on_failed(self, message: str):
        self.progress.hide()
        self.log.append(f"❌ Ошибка: {message}")
        QMessageBox.critical(self, "Ошибка", message)

    def _on_worker_stopped(self, worker: BuildWorker):
        """Слот вызывается уже после реального завершения потока."""
        if self.worker is worker:
            self.worker = None
        worker.deleteLater()
        self._update_controls()

    # ---------- Кнопка «Открыть папку» ----------

    def _set_open_button_idle(self):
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

    def _set_open_button_done(self):
        self.open_btn.setEnabled(True)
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
        """)

    def open_output_dir(self):
        if self.last_output and self.last_output.parent.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_output.parent)))

    def closeEvent(self, event):
        if self.worker is not None:
            QMessageBox.information(
                self,
                "Идёт обработка",
                "Дождитесь завершения создания PDF.",
            )
            event.ignore()
            return
        super().closeEvent(event)

    @staticmethod
    def _notify(title: str, text: str):
        exe = shutil.which("notify-send")
        if exe:
            subprocess.Popen(
                [exe, title, text, "-i", "application-pdf", "-t", "3000"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLE)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
