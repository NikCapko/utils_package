#!/usr/bin/env python3
"""Извлечение субтитров из видео через Whisper.

Технический воркер для video_to_srt.py. Запускается интерпретатором
из отдельного окружения whisper/torch (путь задаёт video_to_srt.py
через WHISPER_PYTHON), поэтому PySide6 здесь не нужен.

Обработка:
  1. ffmpeg извлекает моно-аудио 16 кГц во временный WAV;
  2. по уровню сигнала ищутся паузы, и файл режется на куски ~30 с
     по середине тишины (слова не обрываются на границах);
  3. тихие куски пропускаются без обращения к Whisper;
  4. модель загружается один раз на всю очередь (GPU fp16/fp32);
  5. каждый кусок распознаётся детерминированно (temperature=0),
     с защитой от NaN на GPU и от зацикленных галлюцинаций;
  6. прогресс и служебные сообщения уходят в GUI.

Протокол общения с GUI: строки JSON в stdout с префиксом MARK.
Служебный вывод ffmpeg/whisper уходит в stderr.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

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

_model_state: dict = {"model": None, "fp16": False}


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
    периодически даёт NaN, поэтому включаем его только для RTX/Ampere+.
    На старых GPU (capability < 7.5) fp16 всё равно не даёт выигрыша.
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


def get_model(args):
    """Загружает модель один раз на всю очередь."""
    if _model_state["model"] is not None:
        return _model_state["model"], _model_state["fp16"]

    log(f"Загрузка модели Whisper «{args.model}»…")
    send(type="stage", stage="model", text="Загрузка модели…")
    import torch
    import whisper

    device = "cuda" if torch.cuda.is_available() else "cpu"
    fp16 = device == "cuda" and cuda_fp16_ok(torch)
    try:
        model = whisper.load_model(args.model, device=device, in_memory=True)
    except RuntimeError as exc:
        if device != "cuda" or "out of memory" not in str(exc).lower():
            raise
        log("Не хватило видеопамяти — переключаюсь на CPU", level="warn")
        torch.cuda.empty_cache()
        device = "cpu"
        fp16 = False
        model = whisper.load_model(args.model, device="cpu", in_memory=True)
    _model_state["model"] = model
    _model_state["fp16"] = fp16
    if fp16:
        mode = "GPU, fp16"
    elif device == "cuda":
        mode = "GPU, fp32"
    else:
        mode = "CPU, fp32"
    log(f"Модель загружена: {mode}")
    return model, fp16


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


def transcribe_chunk(model, chunk: Path, language: str | None, fp16: bool):
    """Распознаёт кусок детерминированно, с запасными вариантами.

    Основной проход идёт с temperature=0: одинаковый звук даёт одинаковый
    текст и не «фантазирует» при повторах. Если декодирование зациклилось
    или не дало текста, делаем один повтор со штатным fallback Whisper и
    фиксированным seed, чтобы результат оставался воспроизводимым.
    Также при NaN на GPU переключаемся на fp32.
    """
    common = {
        "language": language,
        "task": "transcribe",
        "condition_on_previous_text": False,
        "verbose": None,
    }

    try:
        result = model.transcribe(str(chunk), fp16=fp16, temperature=0.0, **common)
    except Exception as exc:
        if not fp16 or not _is_nan_error(exc):
            raise
        log("GPU fp16 дал NaN — переключаюсь на fp32", level="warn")
        _model_state["fp16"] = False
        fp16 = False
        result = model.transcribe(str(chunk), fp16=False, temperature=0.0, **common)

    if _result_is_poor(result):
        import torch

        torch.manual_seed(0)
        result = model.transcribe(
            str(chunk),
            fp16=fp16,
            temperature=(0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
            **common,
        )
    return result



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
        audio_path = tmp_dir / "audio.wav"
        extract_audio(video, audio_path, duration, report)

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

        language = None if args.language in ("auto", "") else args.language
        subtitles = []
        total_chunks = len(chunks)
        send(
            type="stage",
            stage="transcribe",
            text=f"Распознавание речи: {total_chunks} фрагм.",
        )

        for i, (chunk, start, _finish) in enumerate(chunks):
            if i in silent:
                report(PREP_SHARE + (1 - PREP_SHARE) * (i + 1) / total_chunks)
                chunk.unlink(missing_ok=True)
                continue

            model, fp16 = get_model(args)
            result = transcribe_chunk(model, chunk, language, fp16)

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
            send(
                type="stage",
                stage="transcribe",
                text=f"Распознавание: {i + 1} из {total_chunks}",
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
    parser.add_argument("--video", action="append", required=True)
    parser.add_argument("--model", default="small")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--chunk-seconds", type=int, default=DEFAULT_CHUNK_SECONDS)
    parser.add_argument("--no-lang-suffix", dest="lang_suffix", action="store_false")
    parser.set_defaults(lang_suffix=True)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    def on_sigterm(_signum, _frame):
        raise SystemExit(130)

    signal.signal(signal.SIGTERM, on_sigterm)

    args = parse_args(argv)
    videos = [Path(v).expanduser() for v in args.video]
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
