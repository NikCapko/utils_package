#!/usr/bin/env python3
"""Извлечение субтитров из видео через Whisper.

Технический воркер для video_to_srt.py. На Linux запускается
интерпретатором из отдельного окружения whisper/torch (путь задаёт
video_to_srt.py через WHISPER_PYTHON), поэтому PySide6 здесь не нужен.
На macOS тот же файл запускается текущим python и передаёт работу
`_whisper_macos.py` (whisper.cpp, Metal); torch и numpy там не нужны.

Linux-обработка:
  1. ffmpeg извлекает моно-аудио 16 кГц во временный WAV;
  2. по уровню сигнала ищутся паузы, и файл режется на куски ~30 с
     по середине тишины (слова не обрываются на границах);
  3. тихие куски пропускаются без обращения к Whisper;
  4. модель загружается один раз на всю очередь: на видеокарту, если
     модель в неё помещается, иначе на процессор; при нехватке видеопамяти
     модель перезагружается на процессоре;
  5. каждый кусок распознаётся детерминированно (temperature=0),
     с защитой от испорченных результатов fp16 и от галлюцинаций;
  6. прогресс, оценка оставшегося времени и сообщения уходят в GUI.

Движок распознавания задаётся аргументом --engine:
  * faster — faster-whisper (CTranslate2) с int8: заметно меньше
    видеопамяти, поэтому на слабых картах помещаются модели крупнее;
  * whisper — openai-whisper на torch (fp32, fp16 только на RTX/Ampere+);
  * auto (по умолчанию) — faster-whisper, если он установлен в окружении.

На macOS аргумент --engine игнорируется: используется whisper.cpp
(см. _whisper_macos.py).

Протокол общения с GUI: строки JSON в stdout с префиксом MARK.
Служебный вывод ffmpeg/whisper уходит в stderr.
Запуск с --probe печатает сведения об устройстве и о том, какие
модели поместятся на видеокарту (нужен GUI до начала работы).
"""

from __future__ import annotations

import argparse
import ctypes
import gc
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MARK = "@@WHISPER@@"
DEFAULT_CHUNK_SECONDS = 30

# Доли прогресса внутри одного файла.
EXTRACT_SHARE = 0.12
ANALYZE_SHARE = 0.03
SLICE_SHARE = 0.02
PREP_SHARE = EXTRACT_SHARE + ANALYZE_SHARE + SLICE_SHARE

# Нарезка по тишине.
LEVEL_FRAME = 0.02  # окно оценки громкости, сек
MIN_SILENCE = 0.25  # минимальная пауза, сек
SILENCE_SEARCH = 8.0  # искать паузу в пределах ±8 с от целевой длины
MIN_CHUNK = 8.0  # не делать кусков короче, сек
SILENT_CHUNK_DB = -55.0  # кусок тише этого уровня не отправляем в Whisper
MIN_SUBTITLE = 0.6  # минимальная длительность реплики, сек

# Параметры моделей Whisper: (миллионов параметров, слоёв декодера,
# ширина слоя). По ним оценивается, поместится ли модель в видеопамять.
MODEL_SPECS = {
    "tiny": (37.8, 4, 384),
    "base": (73.8, 6, 512),
    "small": (241.7, 12, 768),
    "medium": (764.6, 24, 1024),
    "large": (1540.0, 32, 1280),
    # large-v3-turbo: 32 слоя энкодера, но всего 4 слоя декодера.
    "turbo": (809.0, 4, 1280),
    # distil-large-v3: энкодер от large-v3, декодер из двух слоёв.
    "distil-large-v3": (756.0, 2, 1280),
}

# Память сверх весов модели: кэш attention, logits по всему словарю и
# рабочие тензоры. Оценка сверена с замером small: при распознавании
# сверх весов занято 0,14 ГБ, при загрузке — в 1,53 раза больше веса весов.
VRAM_WORK_GIB = 0.15
RAM_WORK_GIB = 0.5
VRAM_LOAD_FACTOR = 1.55  # при загрузке веса временно лежат в fp16 и в fp32
VRAM_MARGIN = 1.1  # запас на фрагментацию памяти видеокарты

# faster-whisper хранит веса в int8: один байт на параметр плюс рабочая
# память. Коэффициенты сверены с замером на GTX 1650: large-v3 занимает
# около 2 ГБ видеопамяти, large-v3-turbo — около 0,6 ГБ.
FASTER_LOAD_FACTOR = 1.15
FASTER_WORK_GIB = 0.35

# Библиотеки CUDA из пакетов torch: CTranslate2 ищет их по имени и без
# этого не может запуститься на видеокарте.
FASTER_CUDA_LIBS = {
    "cublas": ("libcublasLt.so.12", "libcublas.so.12"),
    "cudnn": (
        "libcudnn_ops.so.9",
        "libcudnn_adv.so.9",
        "libcudnn_cnn.so.9",
        "libcudnn_graph.so.9",
        "libcudnn_engines_precompiled.so.9",
        "libcudnn_engines_runtime_compiled.so.9",
        "libcudnn_heuristic.so.9",
        "libcudnn.so.9",
    ),
}

_model_state: dict = {
    "model": None,
    "device": "cpu",
    "fp16": False,
    "engine": "whisper",
    "compute": "",
}


def send(**payload):
    """Отправляет одно сообщение GUI."""
    sys.stdout.write(MARK + json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(text: str, level: str = "info"):
    send(type="log", text=text, level=level)


def probe_duration(path: Path) -> float | None:
    """Длительность файла в секундах (None, если ffprobe не смог)."""
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    try:
        result = subprocess.run(
            [
                exe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        value = float(result.stdout.strip())
        if math.isfinite(value) and value > 0:
            return value
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def ffmpeg_error_text(log_path: Path) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-8:])


def extract_audio(video: Path, audio_path: Path, duration: float | None, report):
    """Извлекает моно-аудио 16 кГц в WAV, сообщая прогресс."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg не найден в PATH")

    error_log = audio_path.with_suffix(".ffmpeg.log")
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-nostdin",
        "-progress",
        "pipe:1",
        "-y",
        "-i",
        str(video),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-af",
        "aresample=async=1:first_pts=0",
        "-c:a",
        "pcm_s16le",
        str(audio_path),
    ]

    log("Извлечение аудио (ffmpeg)…")
    with open(error_log, "w", encoding="utf-8") as err:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            key, _, value = line.strip().partition("=")
            if key not in ("out_time_us", "out_time_ms") or not duration:
                continue
            try:
                seconds = int(value) / 1_000_000
            except ValueError:
                continue
            report(EXTRACT_SHARE * max(0.0, min(seconds / duration, 1.0)))
        proc.wait()

    if proc.returncode != 0:
        details = ffmpeg_error_text(error_log)
        if "matches no streams" in details or "does not contain any stream" in details:
            raise RuntimeError("в видеофайле нет звуковой дорожки")
        raise RuntimeError(
            "ffmpeg не смог извлечь аудио"
            + (f":\n{details}" if details else "")
        )

    if not audio_path.is_file() or audio_path.stat().st_size == 0:
        raise RuntimeError("ffmpeg не создал аудиофайл")


def analyze_silence(audio_path: Path, report) -> tuple[float, list[tuple[float, float]]]:
    """Возвращает длительность и интервалы тишины (по уровню сигнала)."""
    import numpy as np

    with wave.open(str(audio_path), "rb") as wav:
        if wav.getsampwidth() != 2:
            return wav.getnframes() / wav.getframerate(), []
        rate = wav.getframerate()
        channels = wav.getnchannels()
        total_frames = wav.getnframes()
        frame_len = max(1, int(rate * LEVEL_FRAME))
        block_frames = max(frame_len, rate * 5)
        frame_size = 2 * channels

        levels = []
        processed = 0
        last_reported = -1.0
        while True:
            data = wav.readframes(block_frames)
            if not data:
                break
            samples = np.frombuffer(data, dtype="<i2").astype(np.float32)
            usable = (samples.size // frame_len) * frame_len
            if usable:
                frames = samples[:usable].reshape(-1, frame_len)
                rms = np.sqrt(np.mean(frames * frames, axis=1))
                levels.append(20 * np.log10(np.maximum(rms, 1e-6) / 32768.0))
            processed += len(data) // frame_size
            if total_frames:
                fraction = min(processed / total_frames, 1.0)
                if fraction - last_reported >= 0.05:
                    report(EXTRACT_SHARE + ANALYZE_SHARE * fraction)
                    last_reported = fraction

    total = total_frames / rate if rate else 0.0
    if not levels:
        return total, []

    db = np.concatenate(levels)
    floor = float(np.percentile(db, 10))
    threshold = max(-50.0, min(-25.0, floor + 8.0))

    quiet = db < threshold
    edges = np.diff(quiet.astype(np.int8))
    starts = list(np.where(edges == 1)[0] + 1)
    ends = list(np.where(edges == -1)[0] + 1)
    if quiet[0]:
        starts.insert(0, 0)
    if quiet[-1]:
        ends.append(len(quiet))

    intervals = []
    for start, end in zip(starts, ends):
        begin = start * LEVEL_FRAME
        finish = end * LEVEL_FRAME
        if finish - begin >= MIN_SILENCE:
            intervals.append((begin, min(finish, total)))
    return total, intervals


def choose_cuts(total: float, intervals: list[tuple[float, float]], target: float):
    """Точки разреза: ближайшая пауза к каждой кратной target секунде."""
    cuts = []
    pos = float(target)
    last = 0.0
    while pos < total - MIN_CHUNK:
        best = None
        for start, end in intervals:
            middle = (start + end) / 2
            if abs(middle - pos) <= SILENCE_SEARCH:
                key = (abs(middle - pos), -(end - start))
                if best is None or key < best[0]:
                    best = (key, middle)
        cut = best[1] if best else pos
        if cut - last < MIN_CHUNK:
            cut = last + MIN_CHUNK
        if cut >= total - 1.0:
            break
        cuts.append(cut)
        last = cut
        pos = cut + target
    return cuts


def slice_audio(
    audio_path: Path,
    out_dir: Path,
    cuts: list[float],
    total: float,
    report,
) -> list[tuple[Path, float, float]]:
    """Режет WAV на куски по точкам cuts; возвращает (путь, начало, конец)."""
    starts = [0.0] + cuts
    ends = cuts + [total]
    chunks = []

    with wave.open(str(audio_path), "rb") as src:
        rate = src.getframerate()
        channels = src.getnchannels()
        width = src.getsampwidth()
        frame_size = width * channels

        for index, (begin, finish) in enumerate(zip(starts, ends)):
            if finish - begin < 0.05:
                continue
            path = out_dir / f"chunk_{index:05d}.wav"
            first = int(round(begin * rate))
            remaining = int(round(finish * rate)) - first
            src.setpos(first)
            with wave.open(str(path), "wb") as dst:
                dst.setnchannels(channels)
                dst.setsampwidth(width)
                dst.setframerate(rate)
                while remaining > 0:
                    data = src.readframes(min(remaining, 65536))
                    if not data:
                        break
                    dst.writeframes(data)
                    remaining -= len(data) // frame_size
            chunks.append((path, begin, finish))
            report(
                EXTRACT_SHARE
                + ANALYZE_SHARE
                + SLICE_SHARE * (index + 1) / len(starts)
            )
    return chunks


def is_silent(chunk_path: Path) -> bool:
    """Кусок без полезного сигнала — Whisper можно не вызывать."""
    import numpy as np

    try:
        with wave.open(str(chunk_path), "rb") as wav:
            if wav.getsampwidth() != 2:
                return False
            data = wav.readframes(wav.getnframes())
    except (OSError, wave.Error):
        return False
    if not data:
        return True
    samples = np.frombuffer(data, dtype="<i2").astype(np.float32)
    if samples.size == 0:
        return True
    rms = float(np.sqrt(np.mean(samples * samples)))
    if rms <= 0:
        return True
    return 20 * math.log10(rms / 32768.0) < SILENT_CHUNK_DB


def cuda_fp16_ok(torch) -> bool:
    """Можно ли безопасно считать в fp16 на этой видеокарте.

    На Turing без тензорных ядер (GTX 16xx, Quadro T) fp16 в Whisper
    даёт NaN или испорченный текст (проверено на GTX 1650), поэтому
    включаем его только для RTX/Ampere+. На старых GPU
    (capability < 7.5) fp16 всё равно не даёт выигрыша.
    """
    if not torch.cuda.is_available():
        return False
    try:
        major, minor = torch.cuda.get_device_capability(0)
        name = torch.cuda.get_device_name(0).upper()
    except Exception:  # noqa: BLE001 — метаданные GPU не критичны
        return False
    if (major, minor) < (7, 5):
        return False
    return (major, minor) >= (8, 0) or "RTX" in name


def _is_oom(exc: Exception) -> bool:
    return "out of memory" in str(exc).lower()


def _is_missing_cuda_lib(exc: Exception) -> bool:
    """CTranslate2 не нашёл cuBLAS/cuDNN — можно считать на процессоре."""
    text = str(exc).lower()
    return ("libcublas" in text or "libcudnn" in text) and (
        "not found" in text or "cannot be loaded" in text
    )


def model_spec(model: str):
    """Параметры модели: (миллионов параметров, слоёв, ширина) или None."""
    name = model.removesuffix(".en")
    if name in ("large", "large-v1", "large-v2", "large-v3"):
        name = "large"
    if name == "large-v3-turbo":
        name = "turbo"
    return MODEL_SPECS.get(name)


def model_memory(model: str, engine: str = "whisper") -> tuple[float, float] | None:
    """Оценка потребления модели в ГБ: (видеопамять, ОЗУ на процессоре).

    В openai-whisper веса модели всегда лежат в fp32. Сверх них декодер
    держит кэш attention (растёт с числом слоёв и шириной) и logits по
    всему словарю. В faster-whisper веса лежат в int8, поэтому та же
    модель занимает примерно вчетверо меньше памяти.
    """
    spec = model_spec(model)
    if spec is None:
        return None
    params, layers, width = spec
    kv_cache = layers * 2 * (1500 + 448) * width * 4 / 2**30
    if engine == "faster":
        weights = params * 1e6 / 2**30
        run = weights + kv_cache / 2 + FASTER_WORK_GIB
        return round(weights * FASTER_LOAD_FACTOR + FASTER_WORK_GIB, 1), round(
            run + RAM_WORK_GIB, 1
        )
    weights = params * 1e6 * 4 / 2**30
    run = weights + kv_cache + VRAM_WORK_GIB
    vram = max(weights * VRAM_LOAD_FACTOR, run * VRAM_MARGIN)
    return round(vram, 1), round(run + RAM_WORK_GIB, 1)


def engine_available(engine: str) -> bool:
    """Есть ли движок в окружении whisper."""
    if engine == "cpp":
        from _whisper_macos import find_binary

        return find_binary() is not None
    if engine == "faster":
        try:
            import faster_whisper  # noqa: F401 — проверка установки
        except Exception:  # noqa: BLE001 — не установлен или сломан
            return False
        return True
    return True


def resolve_engine(requested: str) -> tuple[str, str]:
    """Какой движок будет использован: (движок, пояснение для лога)."""
    if sys.platform == "darwin":
        return "cpp", ""
    if requested == "whisper":
        return "whisper", ""
    if requested == "faster":
        if engine_available("faster"):
            return "faster", ""
        return (
            "faster",
            "faster-whisper не установлен в окружении whisper — "
            "установите его командой pip install faster-whisper",
        )
    if engine_available("faster"):
        return "faster", ""
    return "whisper", ""


def engine_model_name(model: str, engine: str) -> str:
    """Имя модели в терминах выбранного движка."""
    if engine == "faster" and model == "turbo":
        return "large-v3-turbo"
    return model


def engine_supports_model(model: str, engine: str) -> bool:
    """Модель есть только у faster-whisper (distil-* нет в openai-whisper)."""
    return not (engine != "faster" and model.startswith("distil"))


def faster_cache_dir(model: str) -> Path | None:
    """Папка модели faster-whisper в кэше Hugging Face (None, если неизвестно)."""
    try:
        from faster_whisper.utils import _MODELS
    except Exception:  # noqa: BLE001 — движок не установлен
        return None
    repo = _MODELS.get(model)
    if not repo:
        return None
    hub = os.environ.get("HF_HUB_CACHE")
    root = Path(hub) if hub else Path(
        os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")
    ) / "hub"
    return root / ("models--" + repo.replace("/", "--"))


def probe_device(models: list[str], engine: str = "auto") -> dict:
    """Сведения об устройстве, о движке и о том, какие модели поместятся на GPU."""
    if sys.platform == "darwin":
        from _whisper_macos import probe

        return probe(models)

    import torch

    resolved, engine_note = resolve_engine(engine)
    info: dict = {
        "device": "cpu",
        "fp16": False,
        "gpu": "",
        "vram_total": None,  # None — не удалось узнать
        "vram_free": None,
        "cpu_threads": torch.get_num_threads(),
        "reason": "",
        "engine": resolved,
        "engine_note": engine_note,
    }
    if not torch.cuda.is_available():
        info["reason"] = "видеокарта с CUDA не найдена"
    else:
        info["device"] = "cuda"
        info["fp16"] = cuda_fp16_ok(torch)
        try:
            free, total = torch.cuda.mem_get_info(0)
            info["gpu"] = torch.cuda.get_device_name(0)
            info["vram_total"] = round(total / 2**30, 2)
            info["vram_free"] = round(free / 2**30, 2)
        except Exception:  # noqa: BLE001 — не критично: при загрузке проверим ещё раз
            pass
    info["models"] = {}
    for name in models:
        if not engine_supports_model(name, resolved):
            info["models"][name] = {
                "gpu": False,
                "vram": None,
                "ram": None,
                "note": (
                    "Модель доступна только в faster-whisper — выберите "
                    "этот движок или другую модель."
                ),
            }
            continue
        memory = model_memory(name, resolved)
        on_gpu = choose_device(name, info)[0] == "cuda"
        info["models"][name] = {
            "gpu": on_gpu,
            "vram": memory[0] if memory else None,
            "ram": memory[1] if memory else None,
        }
        notes = []
        if info["device"] == "cuda" and not on_gpu:
            notes.append(model_note(name, memory))
        if not model_cached(engine_model_name(name, resolved), resolved):
            notes.append(
                f"Модель «{name}» ещё не скачана — при первом запуске нужен "
                "доступ к сети."
            )
        if notes:
            info["models"][name]["note"] = "\n".join(notes)
    info["summary"] = summarize_device(info)
    return info


def model_cache_dir() -> Path:
    """Папка кэша whisper (та же, куда качает модели load_model)."""
    default = Path.home() / ".cache"
    return Path(os.environ.get("XDG_CACHE_HOME", default)) / "whisper"


def model_cached(name: str, engine: str = "whisper") -> bool:
    """Модель уже скачана или это локальный файл."""
    try:
        if Path(name).expanduser().is_file():
            return True
    except OSError:
        pass
    if engine == "faster":
        folder = faster_cache_dir(name)
        return bool(folder and folder.is_dir())
    return (model_cache_dir() / f"{name}.pt").is_file()


def ensure_model_available(name: str):
    """Заранее проверяет, что модель можно скачать.

    Без этой проверки urlopen внутри whisper висит без таймаута, и GUI
    бесконечно показывает «Загрузка модели…».
    """
    if model_cached(name):
        return
    import whisper

    url = getattr(whisper, "_MODELS", {}).get(name)
    if not url:
        return
    try:
        urlopen(Request(url, method="HEAD"), timeout=10)
    except HTTPError:
        return  # сервер ответил — скачивание попробует load_model
    except (URLError, OSError) as exc:
        raise RuntimeError(
            f"модель «{name}» ещё не скачана, а скачать её не удалось: "
            "нет доступа к сети"
        ) from exc


def load_model(name: str, device: str):
    """Загружает модель openai-whisper, объясняя сбой скачивания."""
    import whisper

    ensure_model_available(name)
    try:
        return whisper.load_model(name, device=device, in_memory=True)
    except URLError as exc:
        raise RuntimeError(
            f"модель «{name}» отсутствует в кэше, а скачать её не удалось: "
            "нет доступа к сети"
        ) from exc


def model_note(model: str, memory) -> str:
    """Предупреждение для GUI о модели, которая не поместится на видеокарту."""
    text = (
        f"Модель «{model}» не поместится в видеопамять и будет считаться "
        "на процессоре — это в несколько раз медленнее."
    )
    if memory is not None:
        text += f" Потребуется около {gib(memory[1])} ГБ оперативной памяти."
    return text


def choose_device(model: str, info: dict) -> tuple[str, str]:
    """Куда загружать модель: (устройство, причина, если не видеокарта)."""
    if info["device"] != "cuda":
        return "cpu", info["reason"]
    memory = model_memory(model, info.get("engine", "whisper"))
    free = info["vram_free"]
    if memory is not None and free is not None and memory[0] > free:
        return (
            "cpu",
            f"модели нужно около {gib(memory[0])} ГБ видеопамяти, "
            f"свободно {gib(free)} ГБ",
        )
    return "cuda", ""


def gib(value: float) -> str:
    """Объём памяти для сообщений: «3,6»."""
    return f"{value:.1f}".replace(".", ",")


def device_name(info: dict) -> str:
    """Устройство одной строкой: «видеокарта … (3,6 ГБ свободно)»."""
    if info["device"] != "cuda":
        return f"процессор ({info['cpu_threads']} потоков)"
    text = f"видеокарта {info['gpu'] or 'CUDA'}"
    if info["vram_free"] is not None:
        text += f" ({gib(info['vram_free'])} ГБ свободно)"
    return text


def summarize_device(info: dict) -> str:
    """Сведения об устройстве и движке одной строкой (для GUI)."""
    engine = info.get("engine", "whisper")
    engine_text = (
        "faster-whisper (int8)"
        if engine == "faster"
        else "openai-whisper (torch)"
    )
    text = f"Движок: {engine_text}. Устройство: {device_name(info)}"
    if info["device"] != "cuda":
        text = f"{text} — {info['reason']}"
    else:
        fits = [name for name, entry in info["models"].items() if entry["gpu"]]
        if fits:
            text = f"{text}; на ней поместятся: {', '.join(fits)}"
        else:
            text = f"{text}; ни одна из моделей в неё не помещается"
    note = info.get("engine_note", "")
    return f"{text}. ⚠ {note}" if note else text


def describe_device(
    info: dict,
    device: str,
    reason: str,
    fp16: bool,
    compute: str = "",
) -> str:
    """Строка лога о том, где и как будет считаться модель."""
    if device == "cpu":
        text = f"Устройство: {device_name(info)}"
        return f"{text} — {reason}" if reason else text
    if compute:
        return f"Устройство: {device_name(info)}, режим {compute}"
    text = f"Устройство: {device_name(info)}, режим {'fp16' if fp16 else 'fp32'}"
    if not info["fp16"]:
        text += " (fp16 на этой карте не используется)"
    return text


_cuda_libs_loaded = False


def preload_cuda_libs():
    """Подгружает cuBLAS/cuDNN из пакетов torch, чтобы их нашёл CTranslate2.

    CTranslate2 ищет библиотеки по имени, а pip-пакеты nvidia-* кладут их
    в отдельную папку, которой нет в пути загрузчика. Предварительная
    загрузка с RTLD_GLOBAL регистрирует нужные имена, и дальше запуск
    на видеокарте проходит без правки LD_LIBRARY_PATH.
    """
    global _cuda_libs_loaded
    if _cuda_libs_loaded:
        return
    _cuda_libs_loaded = True
    try:
        import torch

        root = Path(torch.__file__).resolve().parent.parent / "nvidia"
    except Exception:  # noqa: BLE001 — нет torch: останется запуск на процессоре
        return
    for package, names in FASTER_CUDA_LIBS.items():
        for name in names:
            lib = root / package / "lib" / name
            if not lib.is_file():
                continue
            try:
                ctypes.CDLL(str(lib), mode=ctypes.RTLD_GLOBAL)
            except OSError:
                pass


def faster_compute_type(device: str) -> str:
    """Точность faster-whisper: int8, а int8_float16 — только на RTX/Ampere+."""
    if device == "cuda":
        import torch

        if cuda_fp16_ok(torch):
            return "int8_float16"
    return "int8"


def load_faster_model(name: str, device: str):
    """Загружает модель faster-whisper, объясняя сбой понятным текстом."""
    import faster_whisper

    compute = faster_compute_type(device)
    if device == "cuda":
        preload_cuda_libs()
    try:
        model = faster_whisper.WhisperModel(
            name, device=device, compute_type=compute
        )
    except Exception as exc:  # noqa: BLE001 — текст ошибки показываем в GUI
        raise RuntimeError(
            f"не удалось загрузить модель faster-whisper «{name}»: {exc}. "
            "Модель скачивается в ~/.cache/huggingface — проверьте доступ "
            "к сети"
        ) from exc
    return model, compute


def load_on_cpu(model_name: str, engine: str = "whisper"):
    """Загружает модель на процессор, освободив прежнюю."""
    import torch

    _model_state["model"] = None
    gc.collect()
    torch.cuda.empty_cache()
    if engine == "faster":
        model, compute = load_faster_model(model_name, "cpu")
    else:
        model, compute = load_model(model_name, "cpu"), ""
    _model_state.update(
        model=model,
        device="cpu",
        fp16=False,
        engine=engine,
        compute=compute,
    )
    return model, compute


def use_cpu(args) -> tuple[object, bool]:
    """Заменяет модель на такую же, но на процессоре."""
    engine = _model_state.get("engine") or resolve_engine(args.engine)[0]
    name = engine_model_name(args.model, engine)
    model, compute = load_on_cpu(name, engine)
    log(f"Модель перезагружена: CPU, {compute or 'fp32'}")
    return model, False


def get_model(args):
    """Загружает модель один раз на всю очередь.

    Модель идёт на видеокарту, если она есть и модель в неё помещается,
    иначе на процессор. Если нехватка видеопамяти обнаружилась только
    при загрузке, модель загружается на процессоре.
    """
    if _model_state["model"] is not None:
        return _model_state["model"], _model_state["fp16"]

    engine, engine_note = resolve_engine(args.engine)
    if engine == "faster" and not engine_available("faster"):
        raise RuntimeError(
            engine_note
            or "faster-whisper не установлен в окружении whisper"
        )
    if not engine_supports_model(args.model, engine):
        raise RuntimeError(
            f"модель «{args.model}» доступна только в faster-whisper — "
            "выберите движок faster-whisper или другую модель"
        )

    model_name = engine_model_name(args.model, engine)
    kind = "faster-whisper" if engine == "faster" else "openai-whisper"
    log(f"Загрузка модели «{model_name}» ({kind})…")
    send(type="stage", stage="model", text="Загрузка модели…")

    info = probe_device([args.model], engine)
    device, reason = choose_device(args.model, info)
    fp16 = engine == "whisper" and device == "cuda" and info["fp16"]
    compute = faster_compute_type(device) if engine == "faster" else ""
    log(describe_device(info, device, reason, fp16, compute))

    if device == "cuda":
        try:
            if engine == "faster":
                model, compute = load_faster_model(model_name, "cuda")
            else:
                model, compute = load_model(model_name, "cuda"), ""
        except RuntimeError as exc:
            if engine == "faster" and _is_missing_cuda_lib(exc):
                log(
                    "Библиотеки CUDA для CTranslate2 не загрузились — "
                    "считаю на процессоре",
                    level="warn",
                )
            elif not _is_oom(exc):
                raise
            else:
                log(
                    "Не хватило видеопамяти при загрузке — переключаюсь "
                    "на процессор",
                    level="warn",
                )
        else:
            _model_state.update(
                model=model,
                device="cuda",
                fp16=fp16,
                engine=engine,
                compute=compute,
            )
            log(f"Модель загружена: GPU, {compute or ('fp16' if fp16 else 'fp32')}")
            return model, fp16

    model, compute = load_on_cpu(model_name, engine)
    log(f"Модель загружена: CPU, {compute or 'fp32'}")
    return model, False


def format_eta(seconds: float) -> str:
    """Примерное оставшееся время: «~40 с», «~12 мин», «~1 ч 15 мин»."""
    seconds = int(seconds)
    if seconds < 60:
        return f"~{max(5, seconds)} с"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"~{minutes} мин"
    return f"~{minutes // 60} ч {minutes % 60} мин"


def format_time(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    milliseconds = int((seconds * 1000) % 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


def normalize_subtitles(subtitles, limit: float | None = None):
    """Убирает наложения и слишком короткие «вспышки» реплик."""
    items = sorted(subtitles, key=lambda item: item[0])
    result = []
    for index, (start, end, text) in enumerate(items):
        if end <= start:
            continue
        next_start = items[index + 1][0] if index + 1 < len(items) else None
        end = max(end, start + MIN_SUBTITLE)
        if next_start is not None:
            end = min(end, next_start)
        if limit:
            end = min(end, limit)
        if end - start >= 0.05:
            result.append((start, end, text))
    return result


def write_srt(subtitles, path: Path):
    """Пишет SRT атомарно, чтобы при сбое не остался битый файл."""
    tmp_path = path.with_name(path.name + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        for i, (start, end, text) in enumerate(subtitles, start=1):
            f.write(f"{i}\n{format_time(start)} --> {format_time(end)}\n{text}\n\n")
    tmp_path.replace(path)


def output_path(video: Path, language: str | None, lang_suffix: bool) -> Path:
    if lang_suffix and language:
        return video.with_name(f"{video.stem}.{language}.srt")
    return video.with_suffix(".srt")


def make_temp_dir(video: Path, index: int) -> Path:
    """Временная папка рядом с видео (на диске), иначе в системной temp."""
    prefix = f".whisper_srt_{os.getpid()}_{index}_"
    try:
        return Path(tempfile.mkdtemp(prefix=prefix, dir=video.parent))
    except OSError:
        return Path(tempfile.mkdtemp(prefix=prefix))


def _is_nan_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "nan" in text or "probability tensor contains" in text


def segment_is_useful(seg: dict) -> bool:
    """Отбрасывает явные галлюцинации на музыке, шуме и повторах."""
    text = seg.get("text", "").strip()
    if not text:
        return False
    # Короткие реплики естественно «сжимаются» сильнее, поэтому
    # compression_ratio проверяем только для длинных зацикленных текстов.
    if len(text) > 80 and seg.get("compression_ratio", 0.0) > 2.4:
        return False
    if seg.get("no_speech_prob", 0.0) > 0.9 and seg.get("avg_logprob", 0.0) < -1.0:
        return False
    if seg.get("avg_logprob", 0.0) < -1.5:
        return False
    return True


def _result_is_poor(result) -> bool:
    """Ответ без единой пригодной реплики — повод повторить распознавание."""
    segments = result.get("segments") or []
    return not any(segment_is_useful(seg) for seg in segments)


def _is_sign_junk(text: str) -> bool:
    """Длинный текст почти без букв — сбой fp16 (например, строка из «!»)."""
    return len(text) > 40 and sum(ch.isalpha() for ch in text) < len(text) // 10


def _result_is_broken(result) -> bool:
    """Все реплики ответа — испорченный текст без ошибки в самом расчёте.

    Смотрим на все реплики, а не только на пригодные: строка из «!» сама
    по себе непригодна, и иначе сбой выглядит как «речь не распознана».
    """
    texts = [seg.get("text", "") for seg in result.get("segments") or []]
    texts = [text for text in texts if text.strip()]
    return bool(texts) and all(_is_sign_junk(text) for text in texts)


def _use_fp32(reason: str):
    log(f"{reason} — переключаюсь на fp32", level="warn")
    _model_state["fp16"] = False


def _transcribe(model, chunk: Path, language: str | None, fp16: bool, temperature):
    """Один вызов Whisper.

    Веса модели всегда лежат в fp32, точность расчёта задаётся при вызове,
    поэтому при NaN в fp32 можно повторить сразу, не перезагружая модель.
    """
    common = {
        "language": language,
        "task": "transcribe",
        "condition_on_previous_text": False,
        "verbose": None,
    }
    try:
        return model.transcribe(
            str(chunk), fp16=fp16, temperature=temperature, **common
        )
    except Exception as exc:
        if not fp16 or not _is_nan_error(exc):
            raise
    _use_fp32("fp16 на этой видеокарте даёт NaN")
    return model.transcribe(str(chunk), fp16=False, temperature=temperature, **common)


def transcribe_chunk(model, chunk: Path, language: str | None, fp16: bool):
    """Распознаёт кусок детерминированно, с запасными вариантами.

    Основной проход идёт с temperature=0: одинаковый звук даёт одинаковый
    текст и не «фантазирует» при повторах. Если декодирование зациклилось
    или не дало текста, делаем один повтор со штатным fallback Whisper и
    фиксированным seed, чтобы результат оставался воспроизводимым.
    Если fp16 на этой видеокарте даёт NaN или испорченный текст, дальше
    считаем в fp32.
    """
    fp16 = fp16 and _model_state["fp16"]
    result = _transcribe(model, chunk, language, fp16, 0.0)

    if fp16 and _result_is_broken(result):
        _use_fp32("fp16 на этой видеокарте даёт испорченный текст")
        fp16 = False
        result = _transcribe(model, chunk, language, False, 0.0)

    if _result_is_poor(result):
        import torch

        torch.manual_seed(0)
        result = _transcribe(
            model,
            chunk,
            language,
            fp16,
            (0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
        )
    return result


def read_samples(path: Path) -> np.ndarray:
    """PCM 16 кГц моно из WAV в float32 [-1, 1] для faster-whisper."""
    import numpy as np

    with wave.open(str(path), "rb") as wav:
        data = wav.readframes(wav.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def _faster_segment(seg) -> dict:
    """Реплика faster-whisper в виде словаря, как у openai-whisper."""
    return {
        "start": seg.start,
        "end": seg.end,
        "text": seg.text,
        "avg_logprob": seg.avg_logprob,
        "no_speech_prob": seg.no_speech_prob,
        "compression_ratio": seg.compression_ratio,
    }


def audio_seconds(path: Path) -> float | None:
    """Длительность WAV по заголовку."""
    try:
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            return wav.getnframes() / rate if rate else None
    except (OSError, wave.Error):
        return None


def _faster_run(model, audio_path: Path, language, temperature):
    """Запускает распознавание всего файла: (генератор реплик, сведения)."""
    return model.transcribe(
        read_samples(audio_path),
        language=language,
        task="transcribe",
        beam_size=5,
        condition_on_previous_text=False,
        temperature=temperature,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
    )


def _collect_segments(segments, total, report):
    """Собирает реплики, показывая прогресс по их времени."""
    collected = []
    last_share = -1.0
    for seg in segments:
        collected.append(_faster_segment(seg))
        share = min(seg.end / total, 0.999) if total else 0.0
        if share - last_share < 0.02:
            continue
        last_share = share
        report(PREP_SHARE + (1 - PREP_SHARE) * share)
        text = f"Распознавание: {format_time(seg.end)} из {format_time(total)}"
        send(type="stage", stage="transcribe", text=text)
    return collected


def transcribe_file(audio_path: Path, args, language, duration, report):
    """Распознаёт весь файл через faster-whisper. Возвращает (реплики, язык)."""
    total = audio_seconds(audio_path) or duration or 0.0
    model, _fp16 = get_model(args)
    try:
        return _transcribe_pass(
            model, audio_path, language, total, duration, report
        )
    except RuntimeError as exc:
        if _model_state["device"] != "cuda" or not _is_oom(exc):
            raise
    # Перезагружаем модель вне обработчика исключения: пока жив traceback,
    # он держит старую модель и не даёт освободить видеопамять.
    log(
        "Не хватило видеопамяти при распознавании — переключаюсь на процессор",
        level="warn",
    )
    model = None
    model, _fp16 = use_cpu(args)
    return _transcribe_pass(model, audio_path, language, total, duration, report)


def _transcribe_pass(model, audio_path, language, total, duration, report):
    """Один проход по файлу с повтором при почти пустом результате."""
    send(type="stage", stage="transcribe", text="Распознавание речи…")

    segments, info = _faster_run(model, audio_path, language, 0.0)
    if language is None and info.language:
        language = info.language
        send(
            type="language",
            code=info.language,
            text=f"Определён язык: {info.language}",
        )
        log(f"Определён язык: {info.language}")

    collected = _collect_segments(segments, total, report)
    if _result_is_poor({"segments": collected}):
        log(
            "Пригодных реплик почти нет — повтор со штатным fallback",
            level="warn",
        )
        segments, _info = _faster_run(
            model,
            audio_path,
            language,
            [0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
        )
        collected = _collect_segments(segments, total, report)

    subtitles = []
    for seg in collected:
        if not segment_is_useful(seg):
            continue
        text = " ".join(seg.get("text", "").split())
        start = seg["start"]
        end = seg["end"]
        if duration:
            start = min(start, duration)
            end = min(end, duration)
        if end - start < 0.05:
            continue
        subtitles.append((start, end, text))
    return subtitles, language


def transcribe_chunks(audio_path: Path, tmp_dir: Path, args, language, duration, report):
    """Режет аудио по паузам и распознаёт каждый кусок через openai-whisper."""
    total, intervals = analyze_silence(audio_path, report)
    total = total or duration or 0.0
    cuts = choose_cuts(total, intervals, args.chunk_seconds)
    if cuts:
        log(f"Нарезка по тишине: {len(cuts) + 1} фрагм.")
    else:
        log("Пауз не найдено — нарезка через равные интервалы")

    chunks = slice_audio(audio_path, tmp_dir, cuts, total, report)
    audio_path.unlink(missing_ok=True)
    if not chunks:
        raise RuntimeError("не удалось нарезать аудио")

    silent = {i for i, (path, _, _) in enumerate(chunks) if is_silent(path)}
    if silent:
        log(f"Тишина: пропущено фрагментов — {len(silent)}")

    subtitles = []
    total_chunks = len(chunks)
    send(
        type="stage",
        stage="transcribe",
        text=f"Распознавание речи: {total_chunks} фрагм.",
    )

    spent = 0.0  # время распознавания уже обработанных кусков
    done = 0
    for i, (chunk, start, _finish) in enumerate(chunks):
        if i in silent:
            report(PREP_SHARE + (1 - PREP_SHARE) * (i + 1) / total_chunks)
            chunk.unlink(missing_ok=True)
            continue

        model, fp16 = get_model(args)
        begun = time.monotonic()
        try:
            result = transcribe_chunk(model, chunk, language, fp16)
            out_of_memory = False
        except RuntimeError as exc:
            if _model_state["device"] != "cuda" or not _is_oom(exc):
                raise
            out_of_memory = True
        if out_of_memory:
            # Перезагружаем модель вне обработчика исключения: пока жив
            # traceback, он держит старую модель и не даёт освободить память.
            log(
                "Не хватило видеопамяти при распознавании — "
                "переключаюсь на процессор",
                level="warn",
            )
            model = None
            model, fp16 = use_cpu(args)
            result = transcribe_chunk(model, chunk, language, fp16)
        spent += time.monotonic() - begun
        done += 1

        if language is None:
            detected = result.get("language")
            if detected and result.get("segments"):
                language = detected
                send(
                    type="language",
                    code=detected,
                    text=f"Определён язык: {detected}",
                )
                log(f"Определён язык: {detected}")

        for seg in result.get("segments", []):
            if not segment_is_useful(seg):
                continue
            text = " ".join(seg.get("text", "").split())
            abs_start = start + seg["start"]
            abs_end = start + seg["end"]
            if duration:
                abs_start = min(abs_start, duration)
                abs_end = min(abs_end, duration)
            if abs_end - abs_start < 0.05:
                continue
            subtitles.append((abs_start, abs_end, text))

        chunk.unlink(missing_ok=True)
        report(PREP_SHARE + (1 - PREP_SHARE) * (i + 1) / total_chunks)
        text = f"Распознавание: {i + 1} из {total_chunks}"
        left = sum(
            1 for number in range(i + 1, total_chunks) if number not in silent
        )
        if left:
            text += f" · осталось {format_eta(left * spent / done)}"
        send(type="stage", stage="transcribe", text=text)

    return subtitles, language



def process_video(video: Path, args, index: int, count: int) -> dict:
    """Полный цикл для одного видео. Возвращает сводку для GUI."""
    tmp_dir = make_temp_dir(video, index)
    send(type="start", file=str(video), index=index, count=count, tmp=str(tmp_dir))

    duration = probe_duration(video)
    if duration:
        log(f"Длительность: {format_time(duration)}")

    def report(fraction: float):
        overall = (index + max(0.0, min(fraction, 1.0))) / count
        send(type="progress", percent=round(overall * 100, 1))

    try:
        if sys.platform == "darwin":
            from _whisper_macos import transcribe_video

            language = None if args.language in ("auto", "") else args.language
            send(type="stage", stage="transcribe", text="Распознавание речи (Metal)…")
            segments, language, srt_path = transcribe_video(
                video,
                tmp_dir,
                args.model,
                language,
                args.lang_suffix,
                report,
                log,
            )
            log(f"Субтитры сохранены: {srt_path} (реплик: {segments})")
            send(
                type="done",
                file=str(video),
                srt=str(srt_path),
                segments=segments,
                language=language,
            )
            return {
                "video": str(video),
                "srt": str(srt_path),
                "segments": segments,
                "language": language,
            }

        audio_path = tmp_dir / "audio.wav"
        extract_audio(video, audio_path, duration, report)

        engine = resolve_engine(args.engine)[0]
        language = None if args.language in ("auto", "") else args.language
        if engine == "faster":
            subtitles, language = transcribe_file(
                audio_path, args, language, duration, report
            )
            audio_path.unlink(missing_ok=True)
        else:
            subtitles, language = transcribe_chunks(
                audio_path, tmp_dir, args, language, duration, report
            )

        subtitles = normalize_subtitles(subtitles, duration)
        if not subtitles:
            log("Речь не распознана — субтитры будут пустыми", level="warn")

        srt_path = output_path(video, language, args.lang_suffix)
        write_srt(subtitles, srt_path)
        log(f"Субтитры сохранены: {srt_path} (реплик: {len(subtitles)})")

        send(
            type="done",
            file=str(video),
            srt=str(srt_path),
            segments=len(subtitles),
            language=language,
        )
        return {
            "video": str(video),
            "srt": str(srt_path),
            "segments": len(subtitles),
            "language": language,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Whisper: видео → SRT")
    parser.add_argument("--video", action="append")
    parser.add_argument(
        "--model",
        action="append",
        help="модель Whisper; вместе с --probe можно указать несколько",
    )
    parser.add_argument("--language", default="auto")
    parser.add_argument(
        "--engine",
        choices=("auto", "faster", "whisper", "cpp"),
        default="auto",
        help="движок: faster-whisper, openai-whisper, whisper.cpp или авто",
    )
    parser.add_argument("--chunk-seconds", type=int, default=DEFAULT_CHUNK_SECONDS)
    parser.add_argument("--no-lang-suffix", dest="lang_suffix", action="store_false")
    parser.add_argument(
        "--probe",
        action="store_true",
        help="сообщить сведения об устройстве и выйти",
    )
    parser.set_defaults(lang_suffix=True)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    def on_sigterm(_signum, _frame):
        raise SystemExit(130)

    signal.signal(signal.SIGTERM, on_sigterm)

    args = parse_args(argv)
    if args.probe:
        print(
            json.dumps(
                probe_device(args.model or ["small"], args.engine),
                ensure_ascii=False,
            )
        )
        return 0
    args.model = (args.model or ["small"])[0]

    _resolved, engine_note = resolve_engine(args.engine)
    if engine_note:
        log(engine_note, level="warn")

    videos = [Path(v).expanduser() for v in args.video or []]
    videos = [v for v in videos if v.is_file()]
    if not videos:
        log("Видеофайлы не найдены", level="error")
        return 2

    failed = 0
    for index, video in enumerate(videos):
        log(f"▶ {video.name}")
        try:
            process_video(video, args, index, len(videos))
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001 — текст показываем в GUI
            failed += 1
            message = f"Ошибка при обработке «{video.name}»: {exc}"
            print(message, file=sys.stderr, flush=True)
            send(
                type="error",
                file=str(video),
                text=str(exc),
            )

    if failed:
        send(type="all_done", failed=failed, total=len(videos))
        return 1
    send(type="all_done", failed=0, total=len(videos))
    return 0


if __name__ == "__main__":
    sys.exit(main())
