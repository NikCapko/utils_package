# Utils Package

Набор независимых настольных утилит на Python и PySide6 для Linux и macOS.
Каждая утилита — отдельный самодостаточный `.py`-файл, который можно
запустить напрямую или из лаунчера.

## Утилиты

| Утилита | Назначение |
| --- | --- |
| `book_description_correct.py` | Редактор текста с нумерацией строк. |
| `case_converter.py` | Преобразование регистра текста. |
| `translit_converter.py` | Транслитерация латиницы в кириллицу. |
| `jwt_decoder.py` | Разбор JWT: заголовок, данные, сроки действия, подпись. |
| `unicode_escape.py` | Декодирование `\uXXXX`-последовательностей. |
| `pdf_image_extractor.py` | Извлечение изображений из PDF. |
| `images_to_pdf.py` | Склейка изображений в PDF, сжатие и подгонка под A4. |
| `video_to_srt.py` | Распознавание речи: видео → `.srt` (Linux — whisper, macOS — whisper.cpp). |
| `adb_commands.py` | Запуск adb-команд на Android-устройстве. |
| `download_counter.py` | Скачивание файлов по ссылке со счётчиком. |
| `links_downloader.py` | Скачивание файлов по списку ссылок. |

Лаунчеры: `launcher.py` — обычное окно, `launcher_tray.py` — иконка в трее.

## Установка

Нужен Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

В `requirements.txt` входят только зависимости GUI (PySide6, PyMuPDF,
Pillow, pystray). На Linux Whisper (`numpy`, `torch`, `openai-whisper`)
ставится в отдельное окружение, путь к его python задаётся переменной
`WHISPER_PYTHON`. Без переменной ищутся `~/Projects/whisper/venv/bin/python`
и `/mnt/Projects/whisper/venv/bin/python`.

На macOS Python-окружение с torch не нужно: субтитры считает нативный
`whisper.cpp` на Metal. Установите его через Homebrew:

```bash
brew install whisper-cpp
```

Модели ggml скачиваются автоматически при первом запуске в
`~/Library/Application Support/utils-launcher/models`. Путь к бинарнику
можно задать переменной `WHISPER_CPP`, к файлу модели — `WHISPER_MODEL`.

## Запуск

```bash
.venv/bin/python launcher.py          # оконный лаунчер
.venv/bin/python launcher_tray.py     # трей-лаунчер
.venv/bin/python case_converter.py    # отдельная утилита
```

`launcher.py` ищет утилиты в `$UTILS_DIR`, затем рядом со своим бинарником,
затем в собственной папке.

Трей читает `~/.config/utils-launcher/utils.json` (путь можно переопределить
переменной `UTILS_CONFIG`):

```json
{
  "title": "Utils",
  "utils": [
    {"name": "case_converter", "path": "~/bin/utils/case_converter"}
  ]
}
```

## Сборка

```bash
./build_utils.sh                      # интерактивное меню (можно несколько)
./build_utils.sh pdf_image_extractor  # одна утилита
./build_utils.sh pdf_image_extractor images_to_pdf  # несколько утилит
./build_utils.sh 1 3 5                # то же по номерам (или 1-3, 1,3,5)
./build_utils.sh --help
```

Скрипт собирает утилиты через PyInstaller и кладёт результат в `~/bin/utils`.
На macOS с `--windowed` получаются `.app`-бандлы. Дополнительные аргументы
PyInstaller задаются в `build.conf`.

## Общее

- Тёмная и светлая темы общие для всех утилит; выбор хранится в
  `~/.config/utils-launcher/theme.json`.
- Долгие операции выполняются в фоне, ошибки показываются диалогом.
- PDF-утилиты поддерживают drag-and-drop и открытие папки с результатом.
- Общие модули начинаются с `_` (`_styles.py`, `_whisper_worker.py`,
  `_whisper_macos.py`) и не считаются отдельными утилитами при сборке.

## Внешние программы

Ставятся отдельно и в `requirements.txt` не входят:

- `ffmpeg` — работа с видео и аудио на Linux;
- Ghostscript (`gs`) и ImageMagick (`convert`/`magick`) — PDF и изображения;
- `adb` из Android platform-tools — `adb_commands.py`;
- окружение с `openai-whisper` и `torch` — `video_to_srt.py` на Linux;
- `whisper.cpp` (`brew install whisper-cpp`) — `video_to_srt.py` на macOS.

Соглашения по разработке и устройству проекта описаны в `AGENTS.md`.
