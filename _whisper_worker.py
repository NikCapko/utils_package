#!/usr/bin/env python3
"""Извлечение субтитров из видео через Whisper.

Технический воркер для video_to_srt.py. Запускается интерпретатором
из /mnt/Projects/whisper/venv, где установлены whisper и torch,
поэтому PySide6 здесь не нужен.

Аудио извлекается и режется на куски одним вызовом ffmpeg, после чего
каждый кусок распознаётся отдельно — так GUI получает прогресс и не
держит в памяти весь звук фильма.

Протокол общения с GUI: строки JSON в stdout с префиксом MARK.
Служебный вывод ffmpeg/whisper уходит в stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

MARK = "@@WHISPER@@"
DEFAULT_CHUNK_SECONDS = 30

# Доля прогресса файла, отведённая на извлечение аудио.
EXTRACT_SHARE = 0.12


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
        return float(result.stdout.strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


def ffmpeg_error_text(log_path: Path) -> str:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-8:])


def extract_chunks(
    video: Path,
    out_dir: Path,
    chunk_seconds: int,
    duration: float | None,
    report,
):
    """Извлекает моно-аудио 16 кГц и режет его на куски по chunk_seconds."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg не найден в PATH")

    pattern = str(out_dir / "chunk_%05d.wav")
    error_log = out_dir / "ffmpeg.log"
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-progress",
        "pipe:1",
        "-y",
        "-i",
        str(video),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "segment",
        "-segment_time",
        str(chunk_seconds),
        "-reset_timestamps",
        "1",
        pattern,
    ]

    log("Извлечение и нарезка аудио (ffmpeg)…")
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
            fraction = max(0.0, min(seconds / duration, 1.0))
            report(fraction * EXTRACT_SHARE)
        proc.wait()

    if proc.returncode != 0:
        details = ffmpeg_error_text(error_log)
        if "does not contain any stream" in details or "matches no streams" in details:
            raise RuntimeError("в видеофайле нет звуковой дорожки")
        raise RuntimeError(
            "ffmpeg не смог извлечь аудио"
            + (f":\n{details}" if details else "")
        )

    chunks = sorted(out_dir.glob("chunk_*.wav"))
    if not chunks:
        raise RuntimeError("ffmpeg не создал ни одного фрагмента аудио")

    log(f"Аудио разбито на фрагменты: {len(chunks)}")
    return chunks


def chunk_offsets(chunks: list[Path], chunk_seconds: int) -> list[float]:
    """Начало каждого куска в секундах от начала видео."""
    offsets = []
    total = 0.0
    for chunk in chunks:
        offsets.append(total)
        total += probe_duration(chunk) or float(chunk_seconds)
    return offsets


def format_time(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    milliseconds = int((seconds * 1000) % 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


def write_srt(subtitles, path: Path):
    with open(path, "w", encoding="utf-8") as f:
        for i, (start, end, text) in enumerate(subtitles, start=1):
            f.write(f"{i}\n{format_time(start)} --> {format_time(end)}\n{text}\n\n")


def output_path(video: Path, language: str | None, lang_suffix: bool) -> Path:
    if lang_suffix and language:
        return video.with_name(f"{video.stem}.{language}.srt")
    return video.with_suffix(".srt")


def process_video(video: Path, args, index: int, count: int) -> dict:
    """Полный цикл для одного видео. Возвращает сводку для GUI."""
    send(type="start", file=str(video), index=index, count=count)

    duration = probe_duration(video)
    if duration:
        log(f"Длительность: {format_time(duration)}")

    def report(fraction: float):
        overall = (index + max(0.0, min(fraction, 1.0))) / count
        send(type="progress", percent=round(overall * 100, 1))

    tmp_dir = Path(tempfile.gettempdir()) / f"whisper_srt_{os.getpid()}_{index}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        chunks = extract_chunks(video, tmp_dir, args.chunk_seconds, duration, report)
        offsets = chunk_offsets(chunks, args.chunk_seconds)

        log(f"Загрузка модели Whisper «{args.model}»…")
        send(type="stage", stage="model", text="Загрузка модели…")
        import whisper

        model = whisper.load_model(args.model, in_memory=True)

        language = None if args.language in ("auto", "") else args.language
        subtitles = []
        total = len(chunks)
        send(
            type="stage",
            stage="transcribe",
            text=f"Распознавание речи: {total} фрагм.",
        )

        for i, chunk in enumerate(chunks):
            result = model.transcribe(
                str(chunk),
                language=language,
                task="transcribe",
                fp16=False,
                verbose=None,
            )
            if language is None:
                language = result.get("language")
                send(
                    type="language",
                    code=language,
                    text=f"Определён язык: {language}",
                )
                log(f"Определён язык: {language}")

            offset = offsets[i]
            for seg in result.get("segments", []):
                text = seg["text"].strip()
                if not text:
                    continue
                subtitles.append(
                    (
                        seg["start"] + offset,
                        seg["end"] + offset,
                        text,
                    )
                )

            done = (i + 1) / total
            report(EXTRACT_SHARE + (1 - EXTRACT_SHARE) * done)
            send(
                type="stage",
                stage="transcribe",
                text=f"Распознавание: {i + 1} из {total}",
            )

        subtitles.sort(key=lambda item: item[0])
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
