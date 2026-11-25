#!/usr/bin/env bash

# Папка с исходными скриптами (где лежат .py файлы)
SCRIPTS_DIR="$(dirname "$(realpath "$0")")"

# Папка для бинарников (создастся автоматически)
BIN_DIR="$HOME/bin/utils"

# Список доступных утилит (имена файлов без расширения)
declare -A UTILS_CONFIG=(
    ["pdf_image_extractor"]="--onefile --windowed --collect-data pymupdf"
    ["images_to_pdf"]="--onefile --windowed --collect-data pymupdf"
    ["unicode_escape"]="--onefile --windowed"
    ["case_converter"]="--onefile --windowed"
    ["book_description_correct"]="--onefile --windowed"
)

# Функция для выбора утилиты по номеру
select_util() {
    echo
    printf "Доступные утилиты:"
    for i in "${!UTILS_CONFIG[@]}"; do
        printf "$((i+1)). $i"
    done

    read -rp "Выберите номер утилиты: " choice

    # Проверяем, что выбор корректен
    if [[ "$choice" =~ ^[0-9]+$ ]] && [[ "$choice" -ge 1 ]] && [[ "$choice" -le ${#UTILS_CONFIG[@]} ]]; then
        # Получаем имя утилиты по номеру (индекс массива = выбор - 1)
        util_name=$(printf "%s\n" "${!UTILS_CONFIG[@]}" | sed -n "${choice}p")
        printf "Выбрана утилита: $util_name"
        return "$util_name"
    else
        printf "Некорректный выбор. Попробуйте снова."
        exit 1
    fi
}

# Сборка утилиты
build_util() {
    local util_name="$1"
    local script_path="$SCRIPTS_DIR/$util_name.py"
    local pyinstaller_args="${UTILS_CONFIG[$util_name]}"

    if [[ ! -f "$script_path" ]]; then
        printf "Ошибка: Скрипт $script_path не найден!"
        exit 1
    fi

    # Создаём папку для бинарников, если её нет
    mkdir -p "$BIN_DIR"

    # Собираем с помощью pyinstaller
    printf "Сборка утилиты $util_name с параметрами: $pyinstaller_args"
    pyinstaller $pyinstaller_args "$script_path" --name "$util_name" --distpath="$BIN_DIR"

    if [[ $? -eq 0 ]]; then
        printf "Успешно собрана утилита: $util_name"
        printf "Бинарник сохранён в: $BIN_DIR/$util_name"
    else
        printf "Ошибка сборки!"
        exit 1
    fi
}

# Основной скрипт
util_name=$(select_util)
build_util "$util_name"
