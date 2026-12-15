"""Общие функции скачивания файлов по HTTP.

Используется утилитами ``download_counter.py`` и ``links_downloader.py``.
Имя начинается с «_», поэтому build_utils.sh не считает модуль отдельной
утилитой; PyInstaller включает его как импортируемый модуль.
"""

import mimetypes
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PySide6.QtCore import QThread, Signal

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) UtilsPackage/1.0"
CHUNK_SIZE = 64 * 1024
MAX_ATTEMPTS = 2
RETRY_PAUSE_MS = 600


# ---------- Имена файлов ----------


def safe_filename(name: str) -> str:
    """Убирает из имени то, что нельзя сохранить на диск."""
    name = name.replace("\\", "_").replace("/", "_").replace("\0", "")
    return name.strip().strip(".")[:150]


def filename_from_url(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    return safe_filename(urllib.parse.unquote(path).rsplit("/", 1)[-1])


def _disposition_filename(value: str) -> str:
    """Имя файла из заголовка Content-Disposition (в том числе filename*)."""
    if not value:
        return ""
    match = re.search(r"filename\*\s*=\s*([^;]+)", value, re.IGNORECASE)
    if match:
        raw = match.group(1).strip().strip('"')
        charset, sep, encoded = raw.partition("''")
        if sep:
            try:
                return urllib.parse.unquote(
                    encoded, encoding=charset or "utf-8", errors="replace"
                )
            except LookupError:
                return urllib.parse.unquote(encoded, errors="replace")
        return urllib.parse.unquote(raw, errors="replace")
    match = re.search(r'filename\s*=\s*"([^"]*)"', value, re.IGNORECASE)
    if match:
        return urllib.parse.unquote(match.group(1), errors="replace")
    match = re.search(r"filename\s*=\s*([^;]+)", value, re.IGNORECASE)
    return (
        urllib.parse.unquote(match.group(1).strip(), errors="replace")
        if match
        else ""
    )


def guess_extension(content_type: str) -> str:
    if not content_type:
        return ""
    ext = mimetypes.guess_extension(content_type.split(";")[0].strip(), strict=False)
    if not ext:
        return ""
    return ".jpg" if ext in (".jpe", ".jpeg") else ext


def filename_for(response, fallback: str) -> str:
    """Имя файла: из Content-Disposition, из адреса или запасное."""
    header_name = safe_filename(
        _disposition_filename(response.headers.get("Content-Disposition", ""))
    )
    url_name = filename_from_url(response.geturl())
    name = header_name or url_name or safe_filename(fallback) or "file"
    if not Path(name).suffix:
        name += guess_extension(response.headers.get_content_type())
    return safe_filename(name) or "file"


def unique_path(directory: Path, name: str) -> Path:
    """Свободный путь: при совпадении добавляет « (1)», « (2)» и т. д."""
    target = directory / name
    if not target.exists():
        return target
    stem = target.stem or "file"
    suffix = target.suffix
    for index in range(1, 10000):
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    return directory / f"{stem}-{index + 1}{suffix}"


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if value < 1024 or unit == "ГБ":
            if unit == "Б":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{num} Б"


def describe_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code} {exc.reason}".strip()
    if isinstance(exc, urllib.error.URLError):
        return f"сеть: {exc.reason}"
    return str(exc) or exc.__class__.__name__


def notify(title: str, text: str) -> None:
    """Всплывающее уведомление через notify-send, если он установлен."""
    exe = shutil.which("notify-send")
    if exe:
        subprocess.Popen(
            [exe, title, text, "-i", "folder-download", "-t", "3000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


# ---------- Загрузка ----------


class DownloadWorker(QThread):
    """Скачивает файлы по списку пар (адрес, запасное имя) в фоне."""

    log_line = Signal(str)
    progress = Signal(int, int)
    # (успешно, с ошибками, всего, остановлено пользователем)
    finished_ok = Signal(int, int, int, bool)

    def __init__(
        self,
        jobs: list[tuple[str, str]],
        directory: Path,
        timeout: int,
        pause_ms: int,
    ):
        super().__init__()
        self.jobs = list(jobs)
        self.directory = Path(directory)
        self.timeout = timeout
        self.pause_ms = pause_ms
        self.cancelled = False

    @property
    def total(self) -> int:
        return len(self.jobs)

    def cancel(self):
        self.cancelled = True

    def run(self):
        total = self.total
        ok = failed = done = 0

        for url, fallback in self.jobs:
            if self.cancelled:
                break
            try:
                result = self._download(url, fallback)
            except Exception as exc:  # noqa: BLE001 — показываем пользователю
                failed += 1
                done += 1
                self.log_line.emit(
                    f"❌ [{done}/{total}] {url}\n    {describe_error(exc)}"
                )
            else:
                if result is None:  # остановлено во время записи
                    break
                done += 1
                ok += 1
                target, size = result
                self.log_line.emit(
                    f"✔ [{done}/{total}] {target.name} — {human_size(size)}"
                )
            self.progress.emit(done, total)
            if self.cancelled:
                break
            self.msleep(self.pause_ms)

        self.finished_ok.emit(ok, failed, total, self.cancelled)

    def _download(self, url: str, fallback: str):
        """Скачивает один файл; возвращает (путь, размер) или None при остановке."""
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self.cancelled:
                return None
            try:
                return self._fetch(url, fallback)
            except urllib.error.HTTPError as exc:
                last_error = exc
                # 4xx повторять бессмысленно: сервер ответит так же.
                if 400 <= exc.code < 500:
                    break
            except Exception as exc:  # noqa: BLE001 — повторяем сетевые сбои
                last_error = exc
            if attempt < MAX_ATTEMPTS:
                if self.cancelled:
                    return None
                self.msleep(RETRY_PAUSE_MS)

        if last_error is not None:
            raise last_error
        raise RuntimeError("не удалось скачать файл")

    def _fetch(self, url: str, fallback: str):
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            name = filename_for(response, fallback)
            target = unique_path(self.directory, name)
            temp = target.with_name(target.name + ".part")
            size = 0
            try:
                with open(temp, "wb") as handle:
                    while True:
                        if self.cancelled:
                            break
                        chunk = response.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        handle.write(chunk)
                        size += len(chunk)
            except Exception:
                temp.unlink(missing_ok=True)
                raise

            if self.cancelled:
                temp.unlink(missing_ok=True)
                return None
            if size == 0:
                temp.unlink(missing_ok=True)
                raise RuntimeError("сервер вернул пустой файл")

            temp.replace(target)
            return target, size
