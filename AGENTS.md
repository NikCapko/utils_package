# AGENTS.md

## О проекте

Набор независимых настольных утилит на Python + PySide6 для Linux
и macOS.
Каждая утилита — отдельный самодостаточный `.py`-файл с собственным
`main()` и `if __name__ == "__main__":`. Общие модули начинаются с `_`
(их сборщик не считает отдельными утилитами). В комплекте есть два
лаунчера: оконный (`launcher.py`) и трей (`launcher_tray.py`).

Пакетной метаинформации нет (`pyproject.toml`, тестов и конфига
линтера), но зависимости перечислены в `requirements.txt`
(`python -m pip install -r requirements.txt`). Зависимости whisper
(`numpy`, `torch`, `openai-whisper`) в него не входят — они ставятся
в отдельное окружение с whisper/torch (путь задаётся `WHISPER_PYTHON`).
Туда же по желанию ставится `faster-whisper` (`pip install
faster-whisper`): он даёт режим int8 и заметно меньше видеопамяти.
Есть локальное окружение `.venv` (Python 3.14) и кэш `.ruff_cache`.

## Структура

| Файл | Назначение |
| --- | --- |
| `_styles.py` | Общие тёмная и светлая темы, палитра, стили кнопок, переключатель темы. Импортируется всеми утилитами. |
| `_whisper_worker.py` | Воркер распознавания речи; на Linux запускается из whisper-venv, на macOS передаёт работу `_whisper_macos.py`. |
| `_whisper_macos.py` | Ветка macOS: whisper.cpp (Metal), avconvert/afconvert, скачивание ggml-моделей. |
| `_download.py` | Общая логика скачивания по HTTP для `download_counter.py` и `links_downloader.py`. |
| `book_description_correct.py` | Редактор текста с нумерацией строк. |
| `case_converter.py` | Преобразование регистра текста. |
| `translit_converter.py` | Транслитерация латиница → кириллица. |
| `jwt_decoder.py` | Разбор JWT: заголовок, данные, сроки действия, подпись. |
| `unicode_escape.py` | Декодирование `\uXXXX`-последовательностей. |
| `pdf_image_extractor.py` | Извлечение изображений из PDF (PyMuPDF, очередь заданий). |
| `images_to_pdf.py` | Склейка изображений в PDF, сжатие, подгонка под A4. |
| `video_to_srt.py` | GUI для Whisper: видео → `.srt` (Linux — faster-whisper/openai-whisper, macOS — whisper.cpp). |
| `adb_commands.py` | Запуск adb-команд на Android-устройстве: выбор устройства, сохранённые команды. |
| `download_counter.py` | Скачивание файлов по ссылке со счётчиком (`{n}` или последнее число в адресе). |
| `links_downloader.py` | Скачивание файлов по нескольким ссылкам (по одной на строку). |
| `launcher.py` | Оконный лаунчер со списком утилит. |
| `launcher_tray.py` | Трей-лаунчер по JSON-конфигу. |
| `requirements.txt` | Зависимости для pip (PySide6, PyMuPDF, Pillow, pystray). |
| `build_utils.sh` | Основной сборщик (PyInstaller). |
| `build.sh` | Старый сборщик с жёстко заданным списком; не расширять. |
| `build.conf` | Доп. аргументы PyInstaller для отдельных утилит. |

## Запуск

```bash
.venv/bin/python launcher.py          # оконный лаунчер
.venv/bin/python video_to_srt.py      # отдельная утилита
```

Из кода утилиты запускаются тем же интерпретатором из `.venv`.
`launcher.py` сам определяет папку с утилитами: `$UTILS_DIR`, затем
папка рядом с бинарником (сборка PyInstaller), затем папка скрипта.
Жёстких путей с именем пользователя нет. На Linux для `video_to_srt.py`
интерпретатор whisper ищется в `~/Projects/whisper/venv/bin/python`
и `/mnt/Projects/whisper/venv/bin/python` (переопределяется
`WHISPER_PYTHON`). На macOS нужен `whisper.cpp` (`brew install
whisper-cpp`), путь к бинарнику — `WHISPER_CPP`, к модели —
`WHISPER_MODEL`; Python-venv с torch не используется.

## Сборка

Предпочтительный способ:

```bash
./build_utils.sh                # интерактивное меню (можно выбрать несколько)
./build_utils.sh pdf_image_extractor
./build_utils.sh pdf_image_extractor images_to_pdf   # несколько утилит
./build_utils.sh 1 3 5          # то же по номерам (или 1-3, 1,3,5)
./build_utils.sh --help
```

Скрипт сам находит утилиты (все `*.py`, кроме `_*`), определяет
Qt-байндинг и кладёт бинарники в `~/bin/utils`. Папка с исходниками
по умолчанию — папка самого скрипта (переопределяется `UTILS_DIR`).
Временные артефакты PyInstaller не остаются в репозитории.
На macOS с `--windowed` PyInstaller собирает `.app`-бандлы, они
переносятся в `~/bin/utils` как есть.

Доп. аргументы задаются в `build.conf` в формате `имя = аргументы`:

```ini
all = --log-level WARN
video_to_srt = --add-data "_whisper_worker.py:." --add-data "_whisper_macos.py:."
```

`build.sh` — устаревший вариант с захардкоженным списком утилит,
новые утилиты в него добавлять не нужно.

## Соглашения

- Утилита — один файл, точка входа `main()`, в конце
  `if __name__ == "__main__": main()`.
- Темы (тёмная и светлая) брать из `_styles.py`: в `main()` вызывать
  `apply_theme(app)`, стили кнопок — через функции `accent_button_style()`,
  `button_idle_style()`, `button_done_style()`. Константы стилей не
  заводить: они зависят от темы, и переключатель темы их не обновит.
- В конце основного layout каждой утилиты добавлять
  `add_theme_toggle(layout)` — кнопка «солнце/луна» в правом нижнем углу.
  Цвета для ручной отрисовки (`QPainter`, подсветка строк) брать из
  `theme_colors()`, а не захардкодивать; при смене темы приходит сигнал
  `theme_changed`.
- Выбранная тема общая для всех утилит и хранится в
  `~/.config/utils-launcher/theme.json`; утилиты следят за этим файлом,
  поэтому тема, переключённая в одном окне, сразу применяется во всех
  остальных открытых утилитах.
- Не дублировать QSS в утилитах.
- Интерфейс, комментарии и docstring'и — на русском.
- Долгие операции (PDF, ffmpeg, whisper) выполнять в `QThread`/отдельном
  процессе, прогресс показывать в GUI; ошибки — через `QMessageBox`.
- Поддерживать drag-and-drop файлов и кнопку открытия папки с
  результатом там, где это уместно (см. `pdf_image_extractor.py`,
  `images_to_pdf.py`).
- Файлы и папки, начинающиеся с `_`, считаются библиотеками и не
  попадают в меню сборки.

## Новая утилита: чек-лист

1. Создать `<name>.py` без ведущего `_`, с `main()`, `apply_theme(app)` из
   `_styles` и `add_theme_toggle(layout)` в конце основного layout.
2. Добавить кнопку в список `TOOLS` в `launcher.py`.
3. При необходимости — строку `<name> = ...` в `build.conf`.
4. Проверить запуск: `.venv/bin/python <name>.py`.
5. При необходимости добавить пункт в конфиг трея
   (`~/.config/utils-launcher/utils.json`).

## Подводные камни

- Внешние зависимости не ставятся автоматически: `ffmpeg`,
  Ghostscript (`gs`), ImageMagick (`convert`/`magick`), whisper/torch
  в отдельном окружении (`WHISPER_PYTHON`), `adb`
  (Android platform-tools), `whisper.cpp` на macOS.
- `video_to_srt.py` на Linux использует видеокарту, только если модель
  в неё помещается (оценка по свободной видеопамяти в
  `_whisper_worker.py`), иначе считает на процессоре; нехватка памяти
  при загрузке или распознавании тоже переводит модель на процессор.
  fp16 включается только на RTX/Ampere+ — на GTX 1650 он даёт
  испорченный текст.
  faster-whisper считает в int8, поэтому на той же карте помещаются
  medium и large-v3; `int8_float16` включается только на RTX/Ampere+,
  на GTX 16xx он тоже даёт мусор. По умолчанию выбран английский язык
  и модель `turbo`; `distil-large-v3` есть только у faster-whisper
  (`distil-*` в openai-whisper нет — воркер сообщает об этом понятной
  ошибкой). CTranslate2 ищет cuBLAS/cuDNN по
  имени, поэтому воркер предварительно подгружает их из пакетов torch
  (`preload_cuda_libs`); без этого запуск на видеокарте падает.
  Модели openai-whisper качаются в `~/.cache/whisper`, модели
  faster-whisper — в `~/.cache/huggingface`; без сети доступны только
  уже скачанные (GUI показывает это до запуска).
- На macOS `video_to_srt.py` работает через `whisper.cpp` и встроенные
  `avconvert`/`afconvert`, без ffmpeg и torch. Модели ggml качаются в
  `~/Library/Application Support/utils-launcher/models`; `distil-*`
  в whisper.cpp нет, поэтому в списке моделей macOS этой строки нет.
- Для `video_to_srt.py` в `build.conf` обязательны оба `--add-data`
  (`_whisper_worker.py` и `_whisper_macos.py`), иначе воркер или
  macOS-ветка не попадут в бандл.
- В `_styles.py` нельзя задавать `background-color` в правилах `QWidget`
  и `QComboBox`: с ним Qt перестаёт рисовать подсветку текущего пункта
  в выпадающих списках. Фон окна и поля берутся из палитры
  (`QPalette.Window`, `QPalette.Base`), а стрелки списков рисуются
  в PNG (`_combo_arrows`), как и у `QSpinBox`.
- Пути к данным внутри PyInstaller-сборки ищутся через `sys._MEIPASS`
  (см. `worker_script()`), не через `__file__`.
- Поддерживаются Linux и macOS; `--windowed` в PyInstaller означает
  запуск без консоли, а на macOS результат — `.app`-бандл.
- `build_utils.sh` совместим с bash 3.2 (стандартный bash в macOS):
  не использовать `mapfile`, `declare -A` и GNU-специфичный
  `find -printf`.
- Тестов нет; минимальная проверка — компиляция и ручной запуск:
  `.venv/bin/python -m py_compile <file>.py`.
