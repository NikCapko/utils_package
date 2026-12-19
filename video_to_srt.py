#!/usr/bin/env python3
"""Видео → субтитры (Whisper).

GUI над `_whisper_worker.py`; способ извлечения зависит от платформы:

* Linux — ffmpeg и Python-окружение whisper/torch (путь задаётся
  переменной `WHISPER_PYTHON`), движок faster-whisper или openai-whisper;
* macOS — whisper.cpp (Metal) и встроенные avconvert/afconvert,
  Python-venv с torch не нужен.

Рядом с видео появляется `.srt` (по умолчанию с кодом языка).
На Linux модель считается на видеокарте, если помещается, иначе на
процессоре; сведения об устройстве GUI узнаёт у воркера (`--probe`).
Само распознавание идёт в отдельном процессе, поэтому GUI остаётся
отзывчивым.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import (
    QProcess,
    QProcessEnvironment,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from _styles import (
    accent_button_style,
    add_theme_toggle,
    apply_theme,
    button_done_style,
    button_idle_style,
)

IS_MACOS = sys.platform == "darwin"
if IS_MACOS:
    from _whisper_macos import find_binary as find_whisper_cpp

# ---------- Константы ----------
VIDEO_EXTS = {
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".webm",
    ".m4v",
    ".wmv",
    ".flv",
    ".ts",
    ".mts",
    ".m2ts",
    ".mpg",
    ".mpeg",
    ".ogv",
    ".3gp",
}
VIDEO_FILTER = (
    "Видео (*.mp4 *.mkv *.avi *.mov *.webm *.m4v *.wmv *.flv *.ts *.mts "
    "*.m2ts *.mpg *.mpeg *.ogv *.3gp);;Все файлы (*)"
)

# Интерпретатор с whisper/torch. Можно переопределить переменной окружения.
def default_whisper_python() -> Path:
    """Ищет python из окружения whisper без привязки к одной системе."""
    env = os.environ.get("WHISPER_PYTHON")
    if env:
        return Path(env).expanduser()

    candidates = [
        Path.home() / "Projects" / "whisper" / "venv" / "bin" / "python",
        Path("/mnt/Projects/whisper/venv/bin/python"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


WHISPER_PYTHON = default_whisper_python()

MARK = "@@WHISPER@@"
CHUNK_SECONDS = 30

MODELS = [
    ("tiny — самый быстрый", "tiny"),
    ("base — быстрый", "base"),
    ("small — баланс (рекомендуется)", "small"),
    ("small.en — английский, чуть точнее small", "small.en"),
    ("medium — точнее, медленнее", "medium"),
    ("medium.en — английский, точнее medium", "medium.en"),
    ("large-v3-turbo — почти large-v3, но быстрее", "turbo"),
    ("large-v3 — максимальная точность", "large-v3"),
]
if not IS_MACOS:
    # distil-* поддерживает только faster-whisper; в whisper.cpp такой модели нет.
    MODELS.insert(
        7, ("distil-large-v3 — английский, быстрый (faster-whisper)", "distil-large-v3")
    )

ENGINES = [
    ("Авто — faster-whisper, если установлен", "auto"),
    ("faster-whisper — int8, меньше памяти", "faster"),
    ("openai-whisper — torch, fp32", "whisper"),
]
if IS_MACOS:
    ENGINES = [("whisper.cpp — Metal (macOS)", "cpp")]

LANGUAGES = [
    ("Автоопределение", "auto"),
    ("English (en)", "en"),
    ("Русский (ru)", "ru"),
    ("Українська (uk)", "uk"),
    ("Deutsch (de)", "de"),
    ("Français (fr)", "fr"),
    ("Español (es)", "es"),
    ("Italiano (it)", "it"),
    ("Português (pt)", "pt"),
    ("Polski (pl)", "pl"),
    ("Türkçe (tr)", "tr"),
    ("Nederlands (nl)", "nl"),
    ("Čeština (cs)", "cs"),
    ("日本語 (ja)", "ja"),
    ("中文 (zh)", "zh"),
    ("한국어 (ko)", "ko"),
    ("العربية (ar)", "ar"),
    ("हिन्दी (hi)", "hi"),
]



def worker_script() -> Path:
    """Путь к воркеру — рядом со скриптом или внутри PyInstaller-бандла."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    else:
        base = Path(__file__).resolve().parent
    return base / "_whisper_worker.py"


def worker_program() -> Path | None:
    """Чей интерпретатор запускает воркер.

    Linux — python из whisper-venv (CUDA/torch), macOS — текущий python
    или python3 из PATH: macOS-ветке воркера нужна только стандартная
    библиотека.
    """
    if not IS_MACOS:
        return WHISPER_PYTHON
    if not getattr(sys, "frozen", False):
        return Path(sys.executable)
    found = shutil.which("python3")
    return Path(found) if found else None


# ---------- Виджеты ----------


class DropZone(QWidget):
    """Принимает drag-and-drop видео или клик для выбора файлов."""

    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMinimumHeight(110)

        layout = QVBoxLayout(self)
        self.label = QLabel(
            "Перетащите видео сюда (можно несколько)\n\n"
            "или нажмите, чтобы выбрать"
        )
        self.label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.label)

    def mousePressEvent(self, event):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите видео", "", VIDEO_FILTER
        )
        if paths:
            self.filesDropped.emit(paths)

    def _video_paths(self, event) -> list[str]:
        result = []
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                path = url.toLocalFile()
                if path and Path(path).suffix.lower() in VIDEO_EXTS:
                    result.append(path)
        return result

    def dragEnterEvent(self, event: QDragEnterEvent):
        if self._video_paths(event):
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
        paths = self._video_paths(event)
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Видео → Субтитры (Whisper)")
        self.resize(720, 850)

        self.proc: QProcess | None = None
        self.pid = 0
        self.last_output: Path | None = None
        self.results: list[dict] = []
        self.errors: list[str] = []
        self.cancelled = False
        self.closing = False
        self.stdout_buf = ""
        self.stderr_buf = ""
        self.probe_proc: QProcess | None = None
        self.device_info: dict | None = None

        self.kill_timer = QTimer(self)
        self.kill_timer.setSingleShot(True)
        self.kill_timer.timeout.connect(self._force_kill)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self.drop_zone = DropZone()
        self.drop_zone.filesDropped.connect(self.add_files)
        layout.addWidget(self.drop_zone)

        # --- список видео ---
        self.count_label = QLabel("Видео: 0")
        layout.addWidget(self.count_label)

        self.video_list = QListWidget()
        self.video_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.video_list.setMinimumHeight(130)
        layout.addWidget(self.video_list, 1)

        list_buttons = QHBoxLayout()
        self.add_btn = QPushButton("Добавить…")
        self.add_btn.clicked.connect(self.choose_files)
        self.remove_btn = QPushButton("Удалить")
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton("Очистить")
        self.clear_btn.clicked.connect(self.clear_videos)
        for btn in (self.add_btn, self.remove_btn, self.clear_btn):
            list_buttons.addWidget(btn)
        layout.addLayout(list_buttons)

        # --- настройки ---
        engine_row = QHBoxLayout()
        engine_row.addWidget(QLabel("Движок:"))
        self.engine_combo = QComboBox()
        for title, value in ENGINES:
            self.engine_combo.addItem(title, value)
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        engine_row.addWidget(self.engine_combo, 1)
        layout.addLayout(engine_row)

        settings = QHBoxLayout()
        settings.addWidget(QLabel("Модель:"))
        self.model_combo = QComboBox()
        for title, value in MODELS:
            self.model_combo.addItem(title, value)
        # Основной язык — английский: turbo даёт качество почти large-v3,
        # оставаясь быстрым на видеокарте.
        self.model_combo.setCurrentIndex(self.model_combo.findData("turbo"))
        self.model_combo.currentIndexChanged.connect(self._update_device_hint)
        settings.addWidget(self.model_combo, 1)

        settings.addSpacing(8)
        settings.addWidget(QLabel("Язык:"))
        self.lang_combo = QComboBox()
        for title, value in LANGUAGES:
            self.lang_combo.addItem(title, value)
        self.lang_combo.setCurrentIndex(self.lang_combo.findData("en"))
        settings.addWidget(self.lang_combo, 1)
        layout.addLayout(settings)

        self.lang_suffix_cb = QCheckBox(
            "Добавлять код языка в имя файла (video.en.srt)"
        )
        self.lang_suffix_cb.setChecked(True)
        layout.addWidget(self.lang_suffix_cb)

        self.device_label = QLabel()
        self.device_label.setObjectName("hint")
        self.device_label.setWordWrap(True)
        self.device_label.hide()
        layout.addWidget(self.device_label)

        if IS_MACOS:
            hint_text = (
                "Субтитры сохраняются рядом с видео. Распознавание: "
                "whisper.cpp на Metal; модели — в "
                "~/Library/Application Support/utils-launcher/models."
            )
        else:
            hint_text = (
                "Субтитры сохраняются рядом с видео. Первый запуск выбранной "
                "модели может занять время (загрузка в ~/.cache/whisper или "
                "~/.cache/huggingface для faster-whisper).\n"
                f"Whisper: {WHISPER_PYTHON}"
            )
        hint = QLabel(hint_text)
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # --- прогресс и лог ---
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        layout.addWidget(self.progress)

        self.status_label = QLabel("Готово к работе")
        self.status_label.setObjectName("status")
        layout.addWidget(self.status_label)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Здесь появится лог обработки…")
        self.log.setMinimumHeight(110)
        layout.addWidget(self.log, 1)

        # --- кнопки ---
        self.start_btn = QPushButton("Создать субтитры")
        self.start_btn.setStyleSheet(accent_button_style())
        self.start_btn.clicked.connect(self.start)
        layout.addWidget(self.start_btn)

        bottom = QHBoxLayout()
        self.cancel_btn = QPushButton("Отмена")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        bottom.addWidget(self.cancel_btn)

        self.open_btn = QPushButton("Открыть папку с результатом")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self.open_output_dir)
        bottom.addWidget(self.open_btn, 1)
        layout.addLayout(bottom)

        add_theme_toggle(layout)

        self._set_open_button_idle()
        self._update_controls()

        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.choose_files)
        delete_shortcut = QShortcut(QKeySequence.Delete, self.video_list)
        delete_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        delete_shortcut.activated.connect(self.remove_selected)

    # ---------- Список файлов ----------

    def _paths(self) -> list[str]:
        paths = []
        for i in range(self.video_list.count()):
            path = self.video_list.item(i).data(Qt.UserRole)
            if path:
                paths.append(path)
        return paths

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Выберите видео", "", VIDEO_FILTER
        )
        if paths:
            self.add_files(paths)

    def add_files(self, paths: list[str]):
        existing = set(self._paths())
        added = 0
        for raw in paths:
            path = str(Path(raw).expanduser().resolve())
            if path in existing:
                self.log.append(f"↩ уже добавлено: {Path(path).name}")
                continue
            if not Path(path).is_file():
                self.log.append(f"⚠ файл не найден: {raw}")
                continue
            if Path(path).suffix.lower() not in VIDEO_EXTS:
                self.log.append(f"⚠ не видео: {Path(path).name}")
                continue

            item = QListWidgetItem(Path(path).name)
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            self.video_list.addItem(item)
            existing.add(path)
            added += 1

        if added:
            self.log.append(f"➕ добавлено видео: {added}")
        self._probe_device()
        self._update_controls()

    def remove_selected(self):
        rows = sorted(
            (self.video_list.row(item) for item in self.video_list.selectedItems()),
            reverse=True,
        )
        for row in rows:
            self.video_list.takeItem(row)
        if rows:
            self._update_controls()

    def clear_videos(self):
        if self.video_list.count():
            answer = QMessageBox.question(
                self,
                "Очистить список",
                "Удалить все видео из списка, сбросить прогресс "
                "и очистить лог?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
            self.video_list.clear()

        self.results.clear()
        self.errors.clear()
        self.last_output = None
        self.progress.setValue(0)
        self.status_label.setText("Готово к работе")
        self.log.clear()
        self._set_open_button_idle()
        self._update_controls()

    # ---------- Запуск ----------

    def start(self):
        videos = self._paths()
        if not videos:
            QMessageBox.information(
                self, "Нет видео", "Сначала добавьте видеофайлы."
            )
            return

        if IS_MACOS:
            if find_whisper_cpp() is None:
                QMessageBox.critical(
                    self,
                    "Не найден whisper.cpp",
                    "Для извлечения субтитров на macOS нужен whisper.cpp:\n"
                    "brew install whisper-cpp",
                )
                return
        elif not WHISPER_PYTHON.is_file():
            QMessageBox.critical(
                self,
                "Не найден Whisper",
                "Не найден интерпретатор с Whisper:\n"
                f"{WHISPER_PYTHON}\n\n"
                "Укажите путь к python из окружения с whisper "
                "в переменной WHISPER_PYTHON.",
            )
            return

        program = worker_program()
        if program is None or not program.is_file():
            QMessageBox.critical(
                self,
                "Не найден python",
                "Не удалось найти интерпретатор python3 для воркера.",
            )
            return

        script = worker_script()
        if not script.is_file():
            QMessageBox.critical(
                self,
                "Не найден воркер",
                f"Файл воркера не найден:\n{script}",
            )
            return

        # Если проверка устройства ещё идёт — прерываем её: воркер сам
        # выберет устройство и сообщит о нём в логе.
        probe = self.probe_proc
        if probe is not None:
            self.probe_proc = None
            probe.kill()
            probe.waitForFinished(500)
            probe.deleteLater()

        note = self._model_note()
        if note and not IS_MACOS:
            answer = QMessageBox.warning(
                self,
                "Модель не поместится в видеопамять",
                f"{note}\n\nВсё равно начать?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        existing = self._existing_subtitles(videos)
        if existing:
            names = "\n".join(p.name for p in existing[:8])
            if len(existing) > 8:
                names += f"\n…и ещё {len(existing) - 8}"
            answer = QMessageBox.question(
                self,
                "Субтитры уже существуют",
                f"Будут перезаписаны файлы:\n{names}\n\nПродолжить?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        self.results.clear()
        self.errors.clear()
        self.cancelled = False
        self.closing = False
        self.stdout_buf = ""
        self.stderr_buf = ""
        self.log.clear()
        self.progress.setValue(0)
        self.status_label.setText("Подготовка…")
        self.last_output = None
        self._set_open_button_idle()

        args = [
            str(script),
            "--model",
            self.model_combo.currentData(),
            "--engine",
            self.engine_combo.currentData(),
            "--language",
            self.lang_combo.currentData(),
            "--chunk-seconds",
            str(CHUNK_SECONDS),
        ]
        if not self.lang_suffix_cb.isChecked():
            args.append("--no-lang-suffix")
        for path in videos:
            args += ["--video", path]

        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")

        proc = QProcess(self)
        proc.setProgram(str(program))
        proc.setArguments(args)
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.SeparateChannels)
        proc.setWorkingDirectory(str(Path.home()))
        proc.readyReadStandardOutput.connect(self._read_stdout)
        proc.readyReadStandardError.connect(self._read_stderr)
        proc.started.connect(self._on_proc_started)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_proc_error)

        self.proc = proc
        self.pid = 0
        self._update_controls()
        self.progress.show()
        self.log.append(f"▶ Запуск Whisper ({len(videos)} видео)")
        proc.start()

    def _existing_subtitles(self, videos: list[str]) -> list[Path]:
        """Существующие .srt, которые могут быть перезаписаны."""
        found = []
        for raw in videos:
            video = Path(raw)
            candidate = video.with_suffix(".srt")
            if candidate.exists():
                found.append(candidate)
            found.extend(
                p
                for p in video.parent.glob(f"{video.stem}.*.srt")
                if p.is_file()
            )
        return sorted(set(found))

    # ---------- Устройство ----------

    def _on_engine_changed(self):
        """Сменился движок — заново узнаём устройство и оценку памяти."""
        self.device_info = None
        self._update_device_hint()
        self._probe_device()

    def _probe_device(self):
        """Узнаёт у воркера устройство и доступность моделей."""
        script = worker_script()
        program = worker_program()
        if program is None or not program.is_file() or not script.is_file():
            return

        probe = self.probe_proc
        if probe is not None:
            self.probe_proc = None
            probe.kill()
            probe.waitForFinished(500)
            probe.deleteLater()

        args = [
            str(script),
            "--probe",
            "--engine",
            self.engine_combo.currentData(),
        ]
        for _, value in MODELS:
            args += ["--model", value]

        proc = QProcess(self)
        proc.setProgram(str(program))
        proc.setArguments(args)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.finished.connect(self._on_probe_finished)
        proc.errorOccurred.connect(self._on_probe_error)
        self.probe_proc = proc
        proc.start()

    def _on_probe_error(self, error):
        if error == QProcess.FailedToStart:
            self.probe_proc = None
            proc = self.sender()
            if proc is not None:
                proc.deleteLater()

    def _on_probe_finished(self):
        proc, self.probe_proc = self.probe_proc, None
        if proc is None:
            return
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        proc.deleteLater()
        for line in text.splitlines():
            if line.startswith("{"):
                try:
                    self.device_info = json.loads(line)
                except ValueError:
                    pass
        self._update_device_hint()

    def _model_note(self) -> str:
        """Предупреждение воркера о выбранной модели (пустая строка, если его нет)."""
        entry = ((self.device_info or {}).get("models") or {}).get(
            self.model_combo.currentData()
        )
        return (entry or {}).get("note", "")

    def _update_device_hint(self):
        """Показывает под настройками устройство и предупреждение о модели."""
        summary = (self.device_info or {}).get("summary", "")
        note = self._model_note()
        text = summary + (f"\n⚠ {note}" if note else "")
        self.device_label.setText(text.strip())
        self.device_label.setVisible(bool(text.strip()))

    # ---------- Процесс ----------

    def _read_stdout(self):
        if self.proc is None:
            return
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.stdout_buf += data
        while "\n" in self.stdout_buf:
            line, self.stdout_buf = self.stdout_buf.split("\n", 1)
            line = line.strip()
            if line:
                self._handle_line(line)

    def _read_stderr(self):
        if self.proc is None:
            return
        data = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace")
        self.stderr_buf += data
        while "\n" in self.stderr_buf:
            line, self.stderr_buf = self.stderr_buf.split("\n", 1)
            line = line.strip()
            if line:
                self.log.append(f"  {line}")

    def _handle_line(self, line: str):
        if not line.startswith(MARK):
            self.log.append(line)
            return
        try:
            message = json.loads(line[len(MARK) :])
        except ValueError:
            self.log.append(line)
            return

        kind = message.get("type")
        if kind == "log":
            text = message.get("text", "")
            if message.get("level") == "warn":
                text = f"⚠ {text}"
            self.log.append(text)
        elif kind == "progress":
            self.progress.setValue(int(round(message.get("percent", 0))))
        elif kind == "stage":
            self.status_label.setText(message.get("text", ""))
        elif kind == "start":
            index = message.get("index", 0) + 1
            count = message.get("count", 1)
            self.status_label.setText(
                f"Файл {index} из {count}: {Path(message.get('file', '')).name}"
            )
        elif kind == "language":
            self.status_label.setText(message.get("text", ""))
        elif kind == "done":
            result = {
                "srt": message.get("srt", ""),
                "segments": message.get("segments", 0),
                "language": message.get("language"),
            }
            self.results.append(result)
            self.last_output = Path(result["srt"])
            self.log.append(
                f"✅ Готово: {self.last_output.name} — реплик: "
                f"{result['segments']}, язык: {result['language'] or '—'}"
            )
            self._set_open_button_done()
        elif kind == "error":
            self.errors.append(message.get("text", ""))
            name = Path(message.get("file", "")).name
            prefix = f"{name}: " if name else ""
            self.log.append(f"❌ {prefix}{message.get('text', '')}")
        elif kind == "all_done":
            self.status_label.setText("Завершено")

    def _on_proc_started(self):
        if self.proc is not None:
            self.pid = self.proc.processId()

    def _on_proc_error(self, error):
        if error == QProcess.FailedToStart:
            program = worker_program() or Path(sys.executable)
            if IS_MACOS:
                title = "Не удалось запустить python для воркера"
                details = (
                    "Проверьте, что python3 доступен в PATH "
                    "(xcode-select --install или Homebrew)."
                )
            else:
                title = "Не удалось запустить интерпретатор Whisper"
                details = (
                    "Проверьте путь или задайте переменную окружения "
                    "WHISPER_PYTHON."
                )
            self.log.append(f"❌ {title}: {program}")
            self.errors.append("воркер не запустился")
            self.proc = None
            self.status_label.setText("Ошибка")
            self._update_controls()
            QMessageBox.critical(
                self,
                "Ошибка запуска",
                f"{title}:\n{program}\n\n{details}",
            )

    def _on_finished(self, exit_code: int, exit_status):
        self.kill_timer.stop()
        process_id = self.pid
        self.pid = 0
        if self.stdout_buf.strip():
            self._handle_line(self.stdout_buf.strip())
        self.stdout_buf = ""
        self.stderr_buf = ""
        self.proc = None

        if process_id:
            self._cleanup_temp(process_id)

        if self.cancelled:
            self.status_label.setText("Отменено")
            self.log.append("⏹ Обработка отменена")
            self.progress.setValue(0)
        elif exit_status == QProcess.NormalExit and exit_code == 0:
            self.progress.setValue(100)
            self.status_label.setText("Готово")
            self.log.append(f"🏁 Готово: файлов — {len(self.results)}")
            self._notify(len(self.results))
        else:
            self.progress.setValue(0)
            self.status_label.setText("Ошибка")
            self.log.append(
                f"❌ Процесс завершился с кодом {exit_code}. "
                "Подробности выше."
            )
            if not self.results:
                if IS_MACOS:
                    hint = (
                        "Подробности в логе. Проверьте, что whisper.cpp "
                        "установлен (brew install whisper-cpp), а модель "
                        "доступна или скачивается."
                    )
                else:
                    hint = (
                        "Подробности в логе. Проверьте, что whisper установлен "
                        "в выбранном venv и ffmpeg доступен в PATH."
                    )
                QMessageBox.critical(
                    self,
                    "Ошибка",
                    "Не удалось создать субтитры.\n\n" + hint,
                )

        self._update_controls()

        if self.closing:
            QTimer.singleShot(0, self.close)

    def _cleanup_temp(self, process_id: int):
        """Убирает временные папки, если воркер не успел сам."""
        roots = {Path(tempfile.gettempdir())}
        roots.update(Path(path).parent for path in self._paths())
        patterns = (
            f".whisper_srt_{process_id}_*",
            f"whisper_srt_{process_id}_*",
        )
        for root in roots:
            for pattern in patterns:
                for path in root.glob(pattern):
                    if path.is_dir():
                        shutil.rmtree(path, ignore_errors=True)

    def cancel(self):
        if self.proc is None or self.proc.state() == QProcess.NotRunning:
            return
        self.cancelled = True
        self.status_label.setText("Останавливаю…")
        self.cancel_btn.setEnabled(False)
        self.proc.terminate()
        self.kill_timer.start(4000)

    def _force_kill(self):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            self.proc.kill()

    # ---------- Интерфейс ----------

    def _update_controls(self):
        busy = self.proc is not None
        has_videos = self.video_list.count() > 0
        self.start_btn.setEnabled(has_videos and not busy)
        self.cancel_btn.setEnabled(busy)
        self.open_btn.setEnabled(self.last_output is not None and not busy)
        self.drop_zone.setEnabled(not busy)
        self.video_list.setEnabled(not busy)
        self.add_btn.setEnabled(not busy)
        self.remove_btn.setEnabled(not busy)
        self.clear_btn.setEnabled(not busy)
        self.model_combo.setEnabled(not busy)
        self.engine_combo.setEnabled(not busy and not IS_MACOS)
        self.lang_combo.setEnabled(not busy)
        self.lang_suffix_cb.setEnabled(not busy)
        self.count_label.setText(f"Видео: {self.video_list.count()}")

    def _set_open_button_idle(self):
        self.open_btn.setStyleSheet(button_idle_style())

    def _set_open_button_done(self):
        self.open_btn.setEnabled(True)
        self.open_btn.setStyleSheet(button_done_style())

    def open_output_dir(self):
        if self.last_output and self.last_output.parent.is_dir():
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.last_output.parent))
            )

    def closeEvent(self, event):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            answer = QMessageBox.question(
                self,
                "Идёт обработка",
                "Субтитры ещё создаются. Остановить и выйти?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer == QMessageBox.Yes:
                self.closing = True
                self.cancel()
            event.ignore()
            return
        super().closeEvent(event)

    @staticmethod
    def _notify(count: int):
        exe = shutil.which("notify-send")
        if not exe:
            return
        text = (
            f"Файлов: {count}"
            if count != 1
            else "Субтитры сохранены рядом с видео"
        )
        subprocess.Popen(
            [exe, "Субтитры получены", text, "-i", "video-x-generic", "-t", "4000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    window = MainWindow()

    # Пути можно передать аргументами или через Nautilus-скрипт.
    extra = sys.argv[1:] + os.environ.get(
        "NAUTILUS_SCRIPT_SELECTED_FILE_PATHS", ""
    ).splitlines()
    extra = [p for p in (p.strip() for p in extra) if p]
    if extra:
        window.add_files(extra)

    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
