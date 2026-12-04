# AGENTS.md

## О проекте

Набор независимых настольных утилит на Python + PySide6 для Linux.
Каждая утилита — отдельный самодостаточный `.py`-файл с собственным
`main()` и `if __name__ == "__main__":`. Общие модули начинаются с `_`
(их сборщик не считает отдельными утилитами). В комплекте есть два
лаунчера: оконный (`launcher.py`) и трей (`launcher_tray.py`).

Репозиторий без пакетной метаинформации: нет `requirements.txt`,
`pyproject.toml`, тестов и конфига линтера. Есть локальное окружение
`.venv` (Python 3.14) и кэш `.ruff_cache`.

## Структура

| Файл | Назначение |
| --- | --- |
| `_styles.py` | Общая тёмная тема, палитра, стили кнопок. Импортируется всеми утилитами. |
| `_whisper_worker.py` | Воркер распознавания речи; запускается отдельным процессом из whisper-venv. |
| `book_description_correct.py` | Редактор текста с нумерацией строк. |
| `case_converter.py` | Преобразование регистра текста. |
| `translit_converter.py` | Транслитерация латиница → кириллица. |
| `jwt_decoder.py` | Разбор JWT: заголовок, данные, сроки действия, подпись. |
| `unicode_escape.py` | Декодирование `\uXXXX`-последовательностей. |
| `pdf_image_extractor.py` | Извлечение изображений из PDF (PyMuPDF, очередь заданий). |
| `images_to_pdf.py` | Склейка изображений в PDF, сжатие, подгонка под A4. |
| `video_to_srt.py` | GUI для Whisper: видео → `.srt` (ffmpeg + whisper). |
| `launcher.py` | Оконный лаунчер со списком утилит. |
| `launcher_tray.py` | Трей-лаунчер по JSON-конфигу. |
| `build_utils.sh` | Основной сборщик (PyInstaller). |
| `build.sh` | Старый сборщик с жёстко заданным списком; не расширять. |
| `build.conf` | Доп. аргументы PyInstaller для отдельных утилит. |

## Запуск

```bash
.venv/bin/python launcher.py          # оконный лаунчер
.venv/bin/python video_to_srt.py      # отдельная утилита
```

Из кода утилиты запускаются тем же интерпретатором из `.venv`.
`launcher.py` и `video_to_srt.py` содержат абсолютные пути
(`/home/nikolay/Projects/utils_package`, `/mnt/Projects/whisper/venv`);
при переносе проекта их нужно править или переопределять переменными
окружения (`WHISPER_PYTHON`).

## Сборка

Предпочтительный способ:

```bash
./build_utils.sh                # интерактивное меню
./build_utils.sh pdf_image_extractor
./build_utils.sh --help
```

Скрипт сам находит утилиты (все `*.py`, кроме `_*`), определяет
Qt-байндинг и кладёт бинарники в `~/bin/utils`. Временные артефакты
PyInstaller не остаются в репозитории.

Доп. аргументы задаются в `build.conf` в формате `имя = аргументы`:

```ini
all = --log-level WARN
video_to_srt = --add-data "_whisper_worker.py:."
```

`build.sh` — устаревший вариант с захардкоженным списком утилит,
новые утилиты в него добавлять не нужно.

## Соглашения

- Утилита — один файл, точка входа `main()`, в конце
  `if __name__ == "__main__": main()`.
- Общую тему и стили брать из `_styles.py` (`apply_dark_theme`,
  `ACCENT_BUTTON_STYLE`, `BUTTON_IDLE_STYLE`, `BUTTON_DONE_STYLE`).
  Не дублировать QSS в утилитах.
- Интерфейс, комментарии и docstring'и — на русском.
- Долгие операции (PDF, ffmpeg, whisper) выполнять в `QThread`/отдельном
  процессе, прогресс показывать в GUI; ошибки — через `QMessageBox`.
- Поддерживать drag-and-drop файлов и кнопку открытия папки с
  результатом там, где это уместно (см. `pdf_image_extractor.py`,
  `images_to_pdf.py`).
- Файлы и папки, начинающиеся с `_`, считаются библиотеками и не
  попадают в меню сборки.

## Новая утилита: чек-лист

1. Создать `<name>.py` без ведущего `_`, с `main()` и тёмной темой из
   `_styles`.
2. Добавить кнопку в список `TOOLS` в `launcher.py`.
3. При необходимости — строку `<name> = ...` в `build.conf`.
4. Проверить запуск: `.venv/bin/python <name>.py`.
5. При необходимости добавить пункт в конфиг трея
   (`~/.config/utils-launcher/utils.json`).

## Подводные камни

- Внешние зависимости не ставятся автоматически: `ffmpeg`,
  Ghostscript (`gs`), ImageMagick (`convert`/`magick`), whisper/torch
  в `/mnt/Projects/whisper/venv`.
- Для `video_to_srt.py` в `build.conf` обязателен
  `--add-data "_whisper_worker.py:."`, иначе воркер не попадёт в бандл.
- Пути к данным внутри PyInstaller-сборки ищутся через `sys._MEIPASS`
  (см. `worker_script()`), не через `__file__`.
- Репозиторий рассчитан на Linux; `--windowed` в PyInstaller здесь
  означает запуск без консоли.
- Тестов нет; минимальная проверка — компиляция и ручной запуск:
  `.venv/bin/python -m py_compile <file>.py`.
