#!/usr/bin/env python3
"""Запуск adb-команд на Android-устройстве.

  * список подключённых устройств (`adb devices -l`) с выбором нужного;
  * команда выполняется через QProcess — окно не зависает, её можно
    остановить;
  * команды можно сохранять, редактировать и удалять; хранятся они в
    ~/.config/utils-launcher/adb_commands.json.

В поле ввода указываются аргументы после `adb`, например:
`shell pm list packages -3`.
"""

import json
import os
import shlex
import sys
import time
from pathlib import Path
from shutil import which

from PySide6.QtCore import QEvent, QProcess, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from _styles import accent_button_style, add_theme_toggle, apply_theme

# Стандартный набор команд для первого запуска (пока нет файла с командами).
DEFAULT_COMMANDS = [
    {"name": "Версия Android", "command": "shell getprop ro.build.version.release"},
    {"name": "Модель устройства", "command": "shell getprop ro.product.model"},
    {"name": "Все свойства устройства", "command": "shell getprop"},
    {"name": "Список всех приложений", "command": "shell pm list packages"},
    {"name": "Сторонние приложения", "command": "shell pm list packages -3"},
    {"name": "Состояние батареи", "command": "shell dumpsys battery"},
    {"name": "IP-адрес Wi-Fi", "command": "shell ip -f inet addr show wlan0"},
    {"name": "Журнал (logcat)", "command": "logcat"},
]

# Состояния устройства из вывода `adb devices -l` -> русский текст.
DEVICE_STATES = {
    "device": "готово",
    "unauthorized": "нет авторизации",
    "offline": "не в сети",
    "recovery": "recovery",
    "sideload": "sideload",
    "booting": "загружается",
    "no": "нет прав",
}

# Вывод ограничивается по числу строк, чтобы долгий logcat не съедал память.
MAX_OUTPUT_LINES = 5000

ADB_MISSING_MESSAGE = (
    "Не найден исполняемый файл adb.\n\n"
    "Установите Android platform-tools (пакет android-tools или adb)\n"
    "и убедитесь, что adb есть в PATH."
)


# ---------- Хранение команд ----------


def commands_path() -> Path:
    """Файл с сохранёнными командами:
    $XDG_CONFIG_HOME/utils-launcher/adb_commands.json."""
    xdg = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(xdg) / "utils-launcher" / "adb_commands.json"


def _backup_broken(path: Path, exc: Exception) -> str:
    """Переименовывает повреждённый файл, чтобы не затереть его при сохранении."""
    backup = path.with_name(f"{path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}")
    message = f"Не удалось прочитать файл команд:\n{path}\n\nОшибка: {exc}\n\n"
    try:
        path.replace(backup)
        message += f"Повреждённый файл переименован в:\n{backup}"
    except OSError:
        message += (
            "Файл не удалось переименовать — при следующем сохранении "
            "он будет перезаписан."
        )
    return message


def load_commands() -> tuple[list[dict], str | None]:
    """Возвращает (команды, текст ошибки или None).

    Если файла ещё нет, возвращается стандартный набор; он попадёт в файл
    только когда пользователь добавит, изменит или удалит команду.
    """
    path = commands_path()
    if not path.is_file():
        return [dict(item) for item in DEFAULT_COMMANDS], None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data["commands"]
        if not isinstance(raw, list):
            raise TypeError("поле commands должно быть списком")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [], _backup_broken(path, exc)

    commands = []
    for item in raw:
        if not (
            isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and isinstance(item.get("command"), str)
        ):
            continue
        commands.append({"name": item["name"], "command": item["command"]})
    return commands, None


def save_commands(commands: list[dict]) -> None:
    """Записывает команды атомарно (через временный файл)."""
    path = commands_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(
        json.dumps({"commands": commands}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


# ---------- Устройства ----------


def parse_devices(text: str) -> list[dict]:
    """Разбирает вывод `adb devices -l`."""
    devices = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[1] not in DEVICE_STATES:
            continue
        props = dict(
            token.split(":", 1) for token in parts[2:] if ":" in token
        )
        devices.append(
            {
                "serial": parts[0],
                "state": parts[1],
                "model": props.get("model", ""),
            }
        )
    return devices


def device_label(device: dict) -> str:
    model = device["model"].replace("_", " ") if device["model"] else "Устройство"
    state = DEVICE_STATES[device["state"]]
    return f"{model} · {device['serial']} · {state}"


# ---------- Диалог добавления и редактирования ----------


class CommandDialog(QDialog):
    """Диалог с полями «Название» и «Команда»."""

    def __init__(
        self,
        parent,
        title: str,
        existing_names: set[str],
        name: str = "",
        command: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.existing_names = existing_names
        self.result_name = ""
        self.result_command = ""

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Название:"))
        self.name_edit = QLineEdit(name)
        self.name_edit.setPlaceholderText("например: Сторонние приложения")
        layout.addWidget(self.name_edit)

        layout.addWidget(QLabel("Команда (аргументы после adb):"))
        self.command_edit = QLineEdit(command)
        self.command_edit.setPlaceholderText("например: shell pm list packages -3")
        layout.addWidget(self.command_edit)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        # Стандартные подписи Qt оставляем бы английскими — задаём свои.
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            "Сохранить"
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            "Отмена"
        )
        self.buttons.accepted.connect(self._try_accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        for edit in (self.name_edit, self.command_edit):
            edit.textChanged.connect(self._validate)
        self._validate()

        # При редактировании имя обычно не меняют — сразу правим команду.
        (self.command_edit if name else self.name_edit).setFocus()

    def _validate(self, *_):
        filled = bool(
            self.name_edit.text().strip() and self.command_edit.text().strip()
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(filled)

    def _try_accept(self):
        name = self.name_edit.text().strip()
        if name in self.existing_names:
            QMessageBox.warning(
                self,
                "Название занято",
                "Команда с таким названием уже есть. Укажите другое название.",
            )
            return
        self.result_name = name
        self.result_command = self.command_edit.text().strip()
        self.accept()


# ---------- Главное окно ----------


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ADB-команды")
        self.resize(880, 780)

        self.proc: QProcess | None = None
        self.devices_proc: QProcess | None = None
        self.cancelled = False
        self.closing = False
        self.commands: list[dict] = []
        self._last_refresh = 0.0
        self._device_signature: list | None = None

        self.kill_timer = QTimer(self)
        self.kill_timer.setSingleShot(True)
        self.kill_timer.timeout.connect(self._force_kill)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # --- устройство ---
        device_row = QHBoxLayout()
        device_row.addWidget(QLabel("Устройство:"))
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(380)
        device_row.addWidget(self.device_combo, 1)
        self.refresh_btn = QPushButton("Обновить")
        self.refresh_btn.clicked.connect(lambda: self.refresh_devices())
        device_row.addWidget(self.refresh_btn)
        layout.addLayout(device_row)

        # --- команда ---
        layout.addWidget(QLabel("Команда (аргументы после adb):"))
        command_row = QHBoxLayout()
        self.command_edit = QLineEdit()
        self.command_edit.setPlaceholderText(
            "например: shell pm list packages -3"
        )
        self.command_edit.returnPressed.connect(self.run_command)
        command_row.addWidget(self.command_edit, 1)

        self.run_btn = QPushButton("Запустить")
        self.run_btn.setStyleSheet(accent_button_style())
        self.run_btn.clicked.connect(self.run_command)
        command_row.addWidget(self.run_btn)

        self.stop_btn = QPushButton("Остановить")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.cancel)
        command_row.addWidget(self.stop_btn)
        layout.addLayout(command_row)

        hint = QLabel(
            "Относительные пути к файлам (например, для install) берутся от "
            "домашней папки. Двойной клик по сохранённой команде переносит её "
            "в поле ввода."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # --- вывод и сохранённые команды: разделитель можно двигать ---
        splitter = QSplitter(Qt.Orientation.Vertical)

        output_box = QWidget()
        output_layout = QVBoxLayout(output_box)
        output_layout.setContentsMargins(0, 0, 0, 0)
        output_layout.setSpacing(6)
        output_layout.addWidget(QLabel("Вывод:"))
        self.output = QTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Здесь появится вывод команды…")
        self.output.document().setMaximumBlockCount(MAX_OUTPUT_LINES)
        output_layout.addWidget(self.output, 1)

        output_buttons = QHBoxLayout()
        output_buttons.addStretch(1)
        clear_btn = QPushButton("Очистить вывод")
        clear_btn.clicked.connect(self.output.clear)
        output_buttons.addWidget(clear_btn)
        copy_btn = QPushButton("Скопировать вывод")
        copy_btn.clicked.connect(self.copy_output)
        output_buttons.addWidget(copy_btn)
        output_layout.addLayout(output_buttons)
        splitter.addWidget(output_box)

        saved_box = QWidget()
        saved_layout = QVBoxLayout(saved_box)
        saved_layout.setContentsMargins(0, 0, 0, 0)
        saved_layout.setSpacing(6)
        saved_layout.addWidget(QLabel("Сохранённые команды:"))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Название", "Команда"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setSortingEnabled(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(0, 260)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.itemDoubleClicked.connect(self.insert_saved_command)
        saved_layout.addWidget(self.tree, 1)

        saved_buttons = QHBoxLayout()
        self.save_btn = QPushButton("Сохранить…")
        self.save_btn.clicked.connect(self.save_current)
        saved_buttons.addWidget(self.save_btn)
        self.edit_btn = QPushButton("Изменить…")
        self.edit_btn.clicked.connect(self.edit_saved_command)
        saved_buttons.addWidget(self.edit_btn)
        self.delete_btn = QPushButton("Удалить")
        self.delete_btn.clicked.connect(self.delete_saved_command)
        saved_buttons.addWidget(self.delete_btn)
        saved_buttons.addStretch(1)
        insert_btn = QPushButton("Вставить в поле")
        insert_btn.clicked.connect(self.insert_saved_command)
        saved_buttons.addWidget(insert_btn)
        self.saved_run_btn = QPushButton("Запустить")
        self.saved_run_btn.clicked.connect(self.run_saved_command)
        saved_buttons.addWidget(self.saved_run_btn)
        saved_layout.addLayout(saved_buttons)
        splitter.addWidget(saved_box)

        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        output_box.setMinimumHeight(140)
        saved_box.setMinimumHeight(180)
        splitter.setSizes([380, 320])
        layout.addWidget(splitter, 1)

        add_theme_toggle(layout)

        self.commands, error = load_commands()
        self.fill_tree()
        if error:
            QMessageBox.warning(self, "Файл команд повреждён", error)

        self.statusBar().showMessage("Подключите устройство и выберите его в списке")
        QTimer.singleShot(0, self.refresh_devices)

    # ---------- Список устройств ----------

    def refresh_devices(self, interactive: bool = True):
        """Обновляет список устройств. interactive=True — запрошено кнопкой."""
        if self.devices_proc is not None:
            return
        if not self._find_adb():
            self.show_devices([])
            self._last_refresh = time.monotonic()
            if interactive:
                QMessageBox.critical(self, "adb не найден", ADB_MISSING_MESSAGE)
            else:
                self.statusBar().showMessage("adb не найден в PATH", 5000)
            return

        proc = QProcess(self)
        proc.setProgram("adb")
        proc.setArguments(["devices", "-l"])
        proc.finished.connect(
            lambda _code, _status, p=proc: self._on_devices_finished(p)
        )
        proc.errorOccurred.connect(
            lambda error, p=proc: self._on_devices_error(p, error)
        )
        self.devices_proc = proc
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Обновление…")
        proc.start()

    @staticmethod
    def _find_adb() -> str | None:
        return which("adb")

    def _finish_devices_query(self, proc: QProcess) -> str:
        """Отдаёт накопленный вывод запроса и освобождает процесс."""
        if self.devices_proc is not proc:
            return ""
        try:
            text = bytes(proc.readAll()).decode("utf-8", "replace")
        except RuntimeError:  # процесс уже удалён при закрытии окна
            text = ""
        self.devices_proc = None
        proc.deleteLater()
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("Обновить")
        self._last_refresh = time.monotonic()
        return text

    def _on_devices_finished(self, proc: QProcess):
        self.show_devices(parse_devices(self._finish_devices_query(proc)))

    def _on_devices_error(self, proc: QProcess, error):
        if error != QProcess.ProcessError.FailedToStart:
            return
        self._finish_devices_query(proc)
        self.show_devices([])
        QMessageBox.critical(self, "adb не найден", ADB_MISSING_MESSAGE)

    def show_devices(self, devices: list[dict]):
        """Заполняет выпадающий список, сохраняя выбор, если устройство осталось.

        Статусная строка меняется, только когда набор устройств изменился,
        чтобы не затирать сообщение о результате последней команды.
        """
        previous = self.selected_serial()
        self.device_combo.clear()
        for device in devices:
            self.device_combo.addItem(device_label(device), device["serial"])

        signature = [(device["serial"], device["state"]) for device in devices]
        if signature != self._device_signature:
            self._device_signature = signature
            if devices:
                self.statusBar().showMessage(f"Устройств: {len(devices)}", 5000)
            else:
                self.statusBar().showMessage("Устройства не найдены", 5000)

        if not devices:
            self.device_combo.addItem("Устройства не найдены", None)
        else:
            index = max(self.device_combo.findData(previous), 0)
            self.device_combo.setCurrentIndex(index)

    def selected_serial(self) -> str | None:
        return self.device_combo.currentData()

    def changeEvent(self, event):
        super().changeEvent(event)
        # При возврате в окно обновляем список: устройство могли подключить.
        if event.type() == QEvent.Type.WindowActivate:
            if time.monotonic() - self._last_refresh > 3:
                self.refresh_devices(interactive=False)

    # ---------- Запуск команды ----------

    def run_command(self):
        if self.proc is not None:
            return
        try:
            args = shlex.split(self.command_edit.text())
        except ValueError as exc:  # например, незакрытая кавычка
            QMessageBox.warning(
                self,
                "Ошибка в команде",
                f"Не удалось разобрать команду:\n{exc}\n\nПроверьте кавычки.",
            )
            return
        if not args:
            self.statusBar().showMessage("Введите команду", 3000)
            return

        serial = self.selected_serial()
        full = ["adb"] + (["-s", serial] if serial else []) + args

        proc = QProcess(self)
        proc.setProgram(full[0])
        proc.setArguments(full[1:])
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(Path.home()))
        proc.readyRead.connect(lambda: self._read_output(proc))
        proc.finished.connect(
            lambda code, _status, p=proc: self.finish_command(p, code)
        )
        proc.errorOccurred.connect(
            lambda error, p=proc: self._on_command_error(p, error)
        )

        self.output.append("")
        self.append_output(f"$ {shlex.join(full)}\n")
        self.cancelled = False
        self.proc = proc
        self.update_controls()
        proc.start()

    def append_output(self, text: str):
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.output.setTextCursor(cursor)
        self.output.insertPlainText(text)

    def _read_output(self, proc: QProcess):
        if proc is not self.proc:
            return
        data = bytes(proc.readAll()).decode("utf-8", "replace")
        if data:
            self.append_output(data)

    def _on_command_error(self, proc: QProcess, error):
        if proc is not self.proc:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self.append_output("\n❌ Не удалось запустить adb\n")
            self.finish_command(proc, None)
            QMessageBox.critical(self, "adb не найден", ADB_MISSING_MESSAGE)

    def finish_command(self, proc: QProcess, exit_code: int | None):
        """Завершает выполнение команды (первый из сигналов error/finished)."""
        if proc is not self.proc:
            return
        self._read_output(proc)
        self.kill_timer.stop()
        self.proc = None
        proc.deleteLater()

        if self.cancelled:
            self.append_output("\n⏹ Остановлено пользователем\n")
            self.statusBar().showMessage("Команда остановлена", 5000)
        elif exit_code is not None:
            self.append_output(f"\n— Завершено, код выхода: {exit_code} —\n")
            result = (
                "Команда выполнена"
                if exit_code == 0
                else "Команда завершилась с ошибкой"
            )
            self.statusBar().showMessage(f"{result} (код {exit_code})", 5000)

        self.update_controls()
        self.refresh_devices(interactive=False)
        if self.closing:
            self.close()

    def cancel(self):
        if self.proc is None or self.proc.state() == QProcess.ProcessState.NotRunning:
            return
        self.cancelled = True
        self.statusBar().showMessage("Останавливаю…")
        self.update_controls()
        self.proc.terminate()
        self.kill_timer.start(3000)

    def _force_kill(self):
        if (
            self.proc is not None
            and self.proc.state() != QProcess.ProcessState.NotRunning
        ):
            self.proc.kill()

    def update_controls(self):
        running = self.proc is not None
        self.run_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running and not self.cancelled)
        self.saved_run_btn.setEnabled(not running)
        self.device_combo.setEnabled(not running)

    def copy_output(self):
        QApplication.clipboard().setText(self.output.toPlainText())
        self.statusBar().showMessage("Вывод скопирован в буфер обмена", 3000)

    def closeEvent(self, event):
        if self.proc is not None:
            answer = QMessageBox.question(
                self,
                "Команда выполняется",
                "Команда ещё выполняется. Остановить её и выйти?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.closing = True
            self.cancel()
            event.ignore()  # окно закроется, когда процесс завершится
            return
        # Дожидаемся фонового запроса списка устройств, чтобы Qt не выдавал
        # предупреждение об уничтожении QProcess с работающим процессом.
        if self.devices_proc is not None:
            self.devices_proc.kill()
            self.devices_proc.waitForFinished(500)
        super().closeEvent(event)

    # ---------- Сохранённые команды ----------

    def fill_tree(self, select: int | None = None):
        self.tree.clear()
        for index, command in enumerate(self.commands):
            item = QTreeWidgetItem([command["name"], command["command"]])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setToolTip(0, f"{command['name']}\n{command['command']}")
            item.setToolTip(1, command["command"])
            self.tree.addTopLevelItem(item)
        if select is not None:
            items = [
                item
                for item in self.tree.findItems("*", Qt.MatchFlag.MatchWildcard)
                if item.data(0, Qt.ItemDataRole.UserRole) == select
            ]
            if items:
                self.tree.setCurrentItem(items[0])
                self.tree.scrollToItem(items[0])

    def _selected_index(self) -> int | None:
        item = self.tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def persist(self) -> bool:
        try:
            save_commands(self.commands)
            return True
        except OSError as exc:
            QMessageBox.critical(
                self, "Ошибка сохранения", f"Не удалось сохранить команды:\n{exc}"
            )
            return False

    def save_current(self):
        command = self.command_edit.text().strip()
        if not command:
            self.statusBar().showMessage("Сначала введите команду", 3000)
            return
        names = {item["name"] for item in self.commands}
        dialog = CommandDialog(
            self, "Сохранить команду", names, command=command
        )
        if not dialog.exec():
            return
        self.commands.append(
            {"name": dialog.result_name, "command": dialog.result_command}
        )
        self.fill_tree(select=len(self.commands) - 1)
        self.persist()

    def edit_saved_command(self):
        index = self._selected_index()
        if index is None:
            self.statusBar().showMessage("Выберите команду в списке", 3000)
            return
        current = self.commands[index]
        names = {item["name"] for i, item in enumerate(self.commands) if i != index}
        dialog = CommandDialog(
            self,
            "Изменить команду",
            names,
            name=current["name"],
            command=current["command"],
        )
        if not dialog.exec():
            return
        current["name"] = dialog.result_name
        current["command"] = dialog.result_command
        self.fill_tree(select=index)
        self.persist()

    def delete_saved_command(self):
        index = self._selected_index()
        if index is None:
            self.statusBar().showMessage("Выберите команду в списке", 3000)
            return
        name = self.commands[index]["name"]
        answer = QMessageBox.question(
            self,
            "Удалить команду",
            f"Удалить сохранённую команду «{name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        del self.commands[index]
        self.fill_tree()
        self.persist()

    def insert_saved_command(self, *args):
        """Ставит команду в поле ввода.

        args[0] — строка списка при двойном клике; при нажатии кнопки
        берётся выделенная строка.
        """
        item = args[0] if args and isinstance(args[0], QTreeWidgetItem) else None
        if item is None:
            item = self.tree.currentItem()
        index = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if index is None:
            return
        self.command_edit.setText(self.commands[index]["command"])
        self.command_edit.setFocus()

    def run_saved_command(self):
        index = self._selected_index()
        if index is None:
            self.statusBar().showMessage("Выберите команду в списке", 3000)
            return
        self.command_edit.setText(self.commands[index]["command"])
        self.run_command()


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
