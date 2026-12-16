"""Извлечение субтитров на macOS через whisper.cpp.

Отдельная ветка для macOS: не нужен Python-venv с torch и CUDA.
Используется нативный `whisper-cli` (Metal на Apple Silicon), а звук
из видео извлекают встроенные `avconvert` и `afconvert`. Модели ggml
скачиваются в ~/Library/Application Support/utils-launcher/models.

Путь к whisper-cli можно задать переменной WHISPER_CPP, к готовому
файлу модели — WHISPER_MODEL, папку моделей — WHISPER_MODEL_DIR.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

APP_NAME = "utils-launcher"

# Модели, которые есть в репозитории ggerganov/whisper.cpp.
MODEL_FILES = {
    "tiny": "ggml-tiny.bin",
    "base": "ggml-base.bin",
    "small": "ggml-small.bin",
    "small.en": "ggml-small.en.bin",
    "medium": "ggml-medium.bin",
    "medium.en": "ggml-medium.en.bin",
    "turbo": "ggml-large-v3-turbo.bin",
    "large-v3": "ggml-large-v3.bin",
}

MODEL_SIZES_MB = {
    "tiny": 75,
    "base": 142,
    "small": 466,
    "small.en": 466,
    "medium": 1500,
    "medium.en": 1500,
    "turbo": 1620,
    "large-v3": 3100,
}

PROGRESS_RE = re.compile(r"progress\s*=\s*(\d+)%")
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"


def model_dir() -> Path:
    env = os.environ.get("WHISPER_MODEL_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "Library" / "Application Support" / APP_NAME / "models"


def model_path(model: str) -> Path:
    explicit = os.environ.get("WHISPER_MODEL")
    if explicit:
        return Path(explicit).expanduser()
    name = MODEL_FILES.get(model)
    if not name:
        supported = ", ".join(sorted(MODEL_FILES))
        raise RuntimeError(
            f"Модель «{model}» не поддерживается whisper.cpp. "
            f"Доступны: {supported}."
        )
    return model_dir() / name


def find_binary() -> Path | None:
    candidates: list[Path] = []
    env = os.environ.get("WHISPER_CPP")
    if env:
        path = Path(env).expanduser()
        candidates.append(path / "whisper-cli" if path.is_dir() else path)

    for name in ("whisper-cli", "whisper-cpp"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))

    candidates += [
        Path("/opt/homebrew/bin/whisper-cli"),
        Path("/usr/local/bin/whisper-cli"),
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def probe(models: list[str]) -> dict:
    """Сведения для GUI: найдены ли whisper.cpp и модели."""
    binary = find_binary()
    info: dict = {
        "device": "mac",
        "engine": "cpp",
        "models": {},
        "summary": "",
    }

    missing = [
        name
        for name in ("avconvert", "afconvert")
        if not (shutil.which(name) or Path("/usr/bin", name).is_file())
    ]
    if not binary:
        message = (
            "whisper.cpp не найден. Установите его командой:\n"
            "brew install whisper-cpp"
        )
        info["summary"] = message
        info["error"] = message
        return info
    if missing:
        message = "Не найдены системные утилиты macOS: " + ", ".join(missing)
        info["summary"] = message
        info["error"] = message
        return info

    machine = platform.machine() or "arm64"
    info["summary"] = (
        f"Устройство: {machine} (whisper.cpp, Metal)\n"
        f"Модели: {model_dir()}"
    )
    for model in models:
        try:
            path = model_path(model)
        except RuntimeError as exc:
            info["models"][model] = {"note": str(exc)}
            continue
        if path.is_file():
            info["models"][model] = {"note": ""}
            continue
        size = MODEL_SIZES_MB.get(model)
        size_text = f" (~{size} МБ)" if size else ""
        info["models"][model] = {
            "note": (
                f"Модель «{model}» ещё не скачана{size_text} — "
                "скачается при первом запуске."
            )
        }
    return info


def ensure_model(model: str, report, log) -> Path:
    """Возвращает путь к модели, при необходимости скачивая её."""
    path = model_path(model)
    if path.is_file() and path.stat().st_size > 1_000_000:
        return path
    if os.environ.get("WHISPER_MODEL"):
        raise RuntimeError(f"Файл модели не найден: {path}")

    url = MODEL_URL + path.name
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    log(f"Скачивание модели {path.name}…")

    try:
        request = Request(url, headers={"User-Agent": "utils-launcher"})
        with urlopen(request, timeout=30) as response:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with open(part, "wb") as out:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if total:
                        report(min(done / total, 1.0))
        if part.stat().st_size < 1_000_000:
            raise RuntimeError("скачанный файл модели слишком мал")
        part.replace(path)
    except (HTTPError, URLError, OSError) as exc:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"не удалось скачать модель {path.name}: {exc}") from exc

    log(f"Модель сохранена: {path}")
    return path


def _run(cmd: list[str], title: str) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return
    details = "\n".join(
        line for line in (result.stderr or result.stdout).splitlines()[-8:]
    )
    raise RuntimeError(title + (f":\n{details}" if details else ""))


def extract_audio(video: Path, audio_path: Path, report, log) -> None:
    """Извлекает моно-аудио 16 кГц в WAV встроенными средствами macOS."""
    avconvert = shutil.which("avconvert") or "/usr/bin/avconvert"
    afconvert = shutil.which("afconvert") or "/usr/bin/afconvert"
    m4a = audio_path.with_suffix(".m4a")

    log("Извлечение аудио (avconvert)…")
    report(0.02)
    _run(
        [
            avconvert,
            "-p",
            "PresetAppleM4A",
            "-s",
            str(video),
            "-o",
            str(m4a),
            "--replace",
        ],
        "avconvert не смог извлечь звук из видео "
        "(для mkv/avi/webm может понадобиться ffmpeg: brew install ffmpeg)",
    )
    _run(
        [
            afconvert,
            str(m4a),
            str(audio_path),
            "-f",
            "WAVE",
            "-d",
            "LEI16@16000",
            "-c",
            "1",
        ],
        "afconvert не смог преобразовать звук в WAV",
    )
    m4a.unlink(missing_ok=True)

    if not audio_path.is_file() or audio_path.stat().st_size == 0:
        raise RuntimeError("не удалось получить аудиофайл")


def output_path(video: Path, language: str | None, lang_suffix: bool) -> Path:
    if lang_suffix and language:
        return video.with_name(f"{video.stem}.{language}.srt")
    return video.with_suffix(".srt")


def transcribe_video(
    video: Path,
    tmp_dir: Path,
    model: str,
    language: str | None,
    lang_suffix: bool,
    report,
    log,
) -> tuple[int, str | None, Path]:
    """Распознаёт видео через whisper.cpp. Возвращает (реплик, язык, srt)."""
    binary = find_binary()
    if not binary:
        raise RuntimeError(
            "whisper.cpp не найден. Установите его командой "
            "brew install whisper-cpp."
        )

    audio_path = tmp_dir / "audio.wav"
    extract_audio(video, audio_path, report, log)

    model_file = ensure_model(
        model, lambda fraction: report(0.10 + 0.25 * fraction), log
    )
    report(0.35)

    prefix = tmp_dir / "result"
    threads = min(8, os.cpu_count() or 4)
    cmd = [
        str(binary),
        "-m",
        str(model_file),
        "-f",
        str(audio_path),
        "-l",
        language or "auto",
        "-osrt",
        "-oj",
        "-of",
        str(prefix),
        "-pp",
        "-np",
        "-t",
        str(threads),
    ]
    log("Распознавание речи (whisper.cpp, Metal)…")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    tail: list[str] = []
    try:
        assert proc.stderr is not None
        for line in proc.stderr:
            line = line.rstrip()
            if not line:
                continue
            match = PROGRESS_RE.search(line)
            if match:
                report(0.35 + 0.63 * int(match.group(1)) / 100)
                continue
            tail.append(line)
            if len(tail) > 20:
                tail.pop(0)
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()

    if proc.returncode != 0:
        details = "\n".join(tail)
        raise RuntimeError(
            "whisper-cli завершился с ошибкой"
            + (f":\n{details}" if details else "")
        )

    srt_tmp = prefix.with_suffix(".srt")
    json_tmp = prefix.with_suffix(".json")
    if not srt_tmp.is_file():
        raise RuntimeError("whisper-cli не создал файл субтитров")

    detected = None
    segments = 0
    try:
        data = json.loads(json_tmp.read_text(encoding="utf-8"))
        detected = (data.get("result") or {}).get("language") or None
        segments = len(data.get("transcription") or [])
    except (OSError, ValueError):
        pass
    json_tmp.unlink(missing_ok=True)

    final_language = detected if language is None else language
    srt_path = output_path(video, final_language, lang_suffix)
    shutil.move(str(srt_tmp), str(srt_path))
    report(1.0)
    return segments, final_language, srt_path
