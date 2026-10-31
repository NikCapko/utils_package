#!/bin/bash

# Папка с исходными скриптами (где лежат .py файлы)
SCRIPTS_DIR="$(dirname "$(realpath "$0")")"

# Папка для бинарников (создастся автоматически)
BIN_DIR="$HOME/bin/utils"

# Список доступных утилит (имена файлов без расширения)
declare -A UTILS_CONFIG=(
    ["pdf_image_extractor"]="--onefile --windowed --collect-data pymupdf"
    ["unicode_escape"]="--onefile --windowed"
    ["case_converter"]="--onefile --windowed"
    ["book_description_correct"]="--onefile --windowed"
)

# Функция для выбора утилиты
select_util() {
    echo "Доступные утилиты:"
    for util in "${!UTILS_CONFIG[@]}"; do
        echo "• $util"
    done

    read -p "Выберите утилиту: " choice

    if [[ -n "${UTILS_CONFIG[$choice]}" ]]; then
        echo "Выбрана утилита: $choice"
        return "$choice"
    else
        echo "Некорректный выбор. Попробуйте снова."
        exit 1
    fi
}

# Сборка утилиты
build_util() {
    local util_name="$1"
    local script_path="$SCRIPTS_DIR/$util_name.py"
    local pyinstaller_args="${UTILS_CONFIG[$util_name]}"

    if [[ ! -f "$script_path" ]]; then
        echo "Ошибка: Скрипт $script_path не найден!"
        exit 1
    fi

    # Создаём папку для бинарников, если её нет
    mkdir -p "$BIN_DIR"

    # Собираем с помощью pyinstaller
    echo "Сборка утилиты $util_name с параметрами: $pyinstaller_args"
    pyinstaller $pyinstaller_args "$script_path" --name "$util_name" --distpath="$BIN_DIR"

    if [[ $? -eq 0 ]]; then
        echo "Успешно собрана утилита: $util_name"
        echo "Бинарник сохранён в: $BIN_DIR/$util_name"
    else
        echo "Ошибка сборки!"
        exit 1
    fi
}

# Основной скрипт
util_name=$(select_util)
build_util "$util_name"
