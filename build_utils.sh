#!/usr/bin/env bash
# ============================================================
# build_utils.sh — сборка Python GUI-утилит в бинарники
#
# Что делает:
#   1. Сканирует папку с исходниками и показывает нумерованное меню
#   2. Выбранные утилиты собирает через PyInstaller (--onefile --windowed)
#      с автоматическим определением Qt-байндинга (PyQt5/6, PySide2/6)
#   3. Готовые бинарники переносит в ~/bin/utils (мусор в /tmp не остаётся)
#
# Использование:
#   ./build_utils.sh              — интерактивное меню (номера/имена, можно несколько)
#   ./build_utils.sh editor       — собрать сразу утилиту editor.py
#   ./build_utils.sh editor viewer — собрать несколько утилит подряд
#   ./build_utils.sh 1 3 5        — то же по номерам (также 1-3 или 1,3,5)
#   ./build_utils.sh --help       — эта справка
#
# Настройка (переменные окружения):
#   UTILS_DIR   — папка с .py исходниками   (по умолчанию папка скрипта)
#   DEST_DIR    — куда класть бинарники     (по умолчанию ~/bin/utils)
#   PYTHON      — интерпретатор для сборки  (по умолчанию python3)
#   BUILD_CONF  — файл с доп. параметрами   (по умолчанию $UTILS_DIR/build.conf)
#
# Примеры:
#   UTILS_DIR=~/projects/pytools ./build_utils.sh viewer
#   PYTHON=/path/to/venv/bin/python ./build_utils.sh
#
# Файлы, начинающиеся с «_» (например _common.py, __init__.py),
# и вложенные папки считаются библиотеками и в меню не попадают.
#
# Дополнительные параметры PyInstaller для отдельных утилит задаются
# в файле build.conf внутри UTILS_DIR. Формат: «имя = аргументы»;
# ключ all/* задаёт аргументы для всех утилит сразу. Значение
# разбирается как shell-строка, поэтому кавычки и пробелы работают.
#
#   # общие для всех утилит:
#   all = --log-level WARN
#   # для editor.py (имя с .py или без):
#   editor = --icon editor.png --add-data "my styles:styles" --exclude-module tests
#
# Путь к конфигу переопределяется: BUILD_CONF=/путь/к/build.conf ./build_utils.sh
# ============================================================

set -euo pipefail

# ----------------------- Настройки -------------------------
# По умолчанию берём папку самого скрипта: репозиторий можно перенести
# или склонировать под любым именем пользователя, путь менять не нужно.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
UTILS_DIR="${UTILS_DIR:-$SCRIPT_DIR}"
DEST_DIR="${DEST_DIR:-$HOME/bin/utils}"
PYTHON="${PYTHON:-python3}"
BUILD_CONF="${BUILD_CONF:-$UTILS_DIR/build.conf}"

# ----------------------- Оформление ------------------------
msg()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m==> %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31mОшибка:\033[0m %s\n' "$*" >&2; exit 1; }

# ----------------------- Справка ---------------------------
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    awk 'NR<=2{next} /^# =+$/{exit} {sub(/^# ?/, ""); print}' "$0"
    exit 0
fi

# ------------------- Проверки окружения --------------------
command -v "$PYTHON" >/dev/null 2>&1 || die "Интерпретатор «$PYTHON» не найден"

if ! "$PYTHON" -c 'import PyInstaller' 2>/dev/null; then
    warn "PyInstaller не установлен для $PYTHON"
    read -rp "Установить сейчас? [y/N]: " ans
    if [[ "$ans" =~ ^[Yy] ]]; then
        "$PYTHON" -m pip install pyinstaller
    else
        die "Установите PyInstaller: pip install --user pyinstaller (или pipx install pyinstaller)"
    fi
fi

[[ -d "$UTILS_DIR" ]] || die "Папка с утилитами не найдена: $UTILS_DIR (задайте UTILS_DIR=/путь)"

# -------------------- Список утилит ------------------------
# mapfile есть только в bash 4+, а в macOS по умолчанию bash 3.2,
# поэтому читаем построчно.
utils=()
while IFS= read -r u; do
    [[ -n "$u" ]] && utils+=("$u")
done < <(find "$UTILS_DIR" -maxdepth 1 -type f -name '*.py' ! -name '_*' \
             -exec basename {} \; | sort)

[[ ${#utils[@]} -gt 0 ]] || die "В $UTILS_DIR нет .py файлов утилит"

# --------- Доп. параметры сборки из build.conf --------------
# Формат: «имя_утилиты = аргументы PyInstaller». Ключ all/* — общие
# аргументы для всех утилит. Значение разбирается как shell-строка.
# Два параллельных массива вместо ассоциативного: bash 3.2 в macOS
# не поддерживает declare -A.
conf_keys=()
conf_vals=()
all_extra=()

if [[ -f "$BUILD_CONF" ]]; then
    msg "Параметры сборки: $BUILD_CONF"
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "${line//[[:space:]]/}" ]] && continue      # пустые строки
        [[ "$line" =~ ^[[:space:]]*# ]] && continue       # комментарии
        if [[ "$line" != *=* ]]; then
            warn "build.conf: пропускаю строку без «=»: $line"
            continue
        fi
        key="${line%%=*}"
        key="${key//[[:space:]]/}"
        key="${key%.py}"
        val="${line#*=}"
        if [[ "$key" == "all" || "$key" == "*" ]]; then
            eval "all_extra+=($val)" || die "build.conf: не разобрать значение для «all»: $val"
            continue
        fi
        found=0
        for u in "${utils[@]}"; do
            [[ "${u%.py}" == "$key" ]] && { found=1; break; }
        done
        if (( found )); then
            conf_keys+=("$key")
            conf_vals+=("$val")
        else
            warn "build.conf: неизвестная утилита «$key» — строка игнорируется"
        fi
    done < "$BUILD_CONF"
fi

# ------------- Определение Qt-байндинга по import ----------
detect_qt() {
    local f="$1"
    if   grep -qE '^[[:space:]]*(from|import)[[:space:]]+PyQt6'   "$f"; then echo "PyQt6"
    elif grep -qE '^[[:space:]]*(from|import)[[:space:]]+PySide6' "$f"; then echo "PySide6"
    elif grep -qE '^[[:space:]]*(from|import)[[:space:]]+PyQt5'   "$f"; then echo "PyQt5"
    elif grep -qE '^[[:space:]]*(from|import)[[:space:]]+PySide2' "$f"; then echo "PySide2"
    else echo ""
    fi
}

# --------------------- Выбор утилит -----------------------
selected_files=()

show_menu() {
    echo
    msg "Доступные утилиты ($UTILS_DIR):"
    local i=1 u
    for u in "${utils[@]}"; do
        printf '  %2d) %s\n' "$i" "${u%.py}"
        i=$((i + 1))
    done
}

# Добавляет утилиту к выбору без повторов.
add_file() {
    local candidate="$1" existing i=0
    while (( i < ${#selected_files[@]} )); do
        existing="${selected_files[i]}"
        [[ "$existing" == "$candidate" ]] && return 0
        i=$((i + 1))
    done
    selected_files+=("$candidate")
}

# Разбирает выбор: номера, имена и диапазоны «2-4»; разделители — пробел
# или запятая. Возвращает 0, если выбрана хотя бы одна утилита и нет ошибок.
parse_selection() {
    local input="$1" token start end i u found
    local bad=0
    local -a tokens=()
    input="${input//,/ }"
    # read -a не раскрывает шаблоны (glob) и сам убирает лишние пробелы.
    IFS=$' \t' read -ra tokens <<< "$input" || true
    (( ${#tokens[@]} > 0 )) || return 1
    for token in "${tokens[@]}"; do
        if [[ "$token" =~ ^([0-9]+)-([0-9]+)$ ]]; then
            start="${BASH_REMATCH[1]}"
            end="${BASH_REMATCH[2]}"
            if (( start < 1 || end > ${#utils[@]} || start > end )); then
                warn "Неверный диапазон «$token» (доступно 1-${#utils[@]})"
                bad=1
                continue
            fi
            i=$start
            while (( i <= end )); do
                add_file "${utils[i - 1]}"
                i=$((i + 1))
            done
            continue
        fi
        if [[ "$token" =~ ^[0-9]+$ ]]; then
            if (( token < 1 || token > ${#utils[@]} )); then
                warn "Нет утилиты с номером $token (доступно 1-${#utils[@]})"
                bad=1
                continue
            fi
            add_file "${utils[token - 1]}"
            continue
        fi
        found=0
        for u in "${utils[@]}"; do
            if [[ "${u%.py}" == "$token" || "$u" == "$token" ]]; then
                add_file "$u"
                found=1
                break
            fi
        done
        if (( ! found )); then
            warn "Не найдено: «$token»"
            bad=1
        fi
    done
    (( bad == 0 && ${#selected_files[@]} > 0 ))
}

if [[ $# -ge 1 ]]; then
    selected_files=()
    if ! parse_selection "$*"; then
        show_menu
        die "Не удалось выбрать утилиты: $*"
    fi
else
    show_menu
    echo "  Можно выбрать несколько: номера и/или имена через пробел или запятую."
    echo "  Диапазон задаётся так: 2-4."
    while true; do
        read -rp "Что собирать (пусто — выход): " ans
        [[ -z "$ans" ]] && exit 0
        selected_files=()
        if parse_selection "$ans"; then
            break
        fi
        warn "Попробуйте ещё раз: например, «1 3» или «pdf_image_extractor,video_to_srt»"
    done
fi

# ----------------------- Сборка ----------------------------
# Собирает одну утилиту. Вызывается в подпроцессе, поэтому ошибка одной
# сборки не прерывает остальные; код возврата — успех/неудача.
build_one() {
    local file="$1"
    local name="${file%.py}"
    local src="$UTILS_DIR/$file"
    local binding app bin conf_val conf_i
    local -a pyi_args=() extra=()

    [[ -f "$src" ]] || { warn "Файл не найден: $src"; return 1; }

    msg "Сборка: $name ($src)"

    binding="$(detect_qt "$src")"
    if [[ -n "$binding" ]]; then
        msg "Обнаружен GUI-фреймворк: $binding"
    else
        warn "Qt-байндинг в импортах не обнаружен — собираю без дополнительных флагов"
    fi

    # Всё сборочное хозяйство — во временную папку, после сборки удаляется.
    # tmp намеренно не local: trap EXIT сработает уже после выхода из функции.
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT

    pyi_args=(
        --onefile
        --windowed
        --noconfirm
        --name "$name"
        --distpath "$tmp/dist"
        --workpath "$tmp/work"
        --specpath "$tmp/spec"
    )

    case "$binding" in
        PyQt5)   pyi_args+=(--hidden-import PyQt5) ;;
        PyQt6)   pyi_args+=(--hidden-import PyQt6) ;;
        PySide2) pyi_args+=(--hidden-import PySide2) ;;
        PySide6) pyi_args+=(--hidden-import PySide6) ;;
    esac

    # Параметры из build.conf: общие + персональные для этой утилиты
    if [[ ${#all_extra[@]} -gt 0 ]]; then
        extra+=("${all_extra[@]}")
    fi
    conf_val=""
    for conf_i in "${!conf_keys[@]}"; do
        if [[ "${conf_keys[conf_i]}" == "$name" ]]; then
            conf_val="${conf_vals[conf_i]}"
            break
        fi
    done
    if [[ -n "$conf_val" ]]; then
        eval "extra+=($conf_val)" || die "build.conf: не разобрать значение для «$name»: $conf_val"
    fi
    if [[ ${#extra[@]} -gt 0 ]]; then
        msg "Доп. параметры: ${extra[*]}"
        pyi_args+=("${extra[@]}")
    fi

    # PyInstaller разрешает относительные пути в --add-data/--add-binary
    # и --icon относительно папки spec-файла, а не текущего каталога,
    # поэтому поднимаем их до абсолютных (база — UTILS_DIR). Благодаря
    # этому в build.conf можно писать просто:  demo_tool = --add-data data.txt:data
    fix_paths() {
        local -a in=("${pyi_args[@]}") out=()
        local i=0 n=${#in[@]} a next pair src dst pfx
        while (( i < n )); do
            a="${in[i]}"
            case "$a" in
                --add-data|--add-binary)
                    next="${in[i + 1]:-}"
                    if [[ "$next" == *:* && "$next" != *";"* ]]; then
                        src="${next%%:*}"; dst="${next#*:}"
                        [[ "$src" != /* ]] && next="$UTILS_DIR/$src:$dst"
                    fi
                    if [[ -n "$next" ]]; then out+=("$a" "$next"); i=$((i + 2)); else out+=("$a"); i=$((i + 1)); fi ;;
                --add-data=*|--add-binary=*)
                    pfx="${a%%=*}"; pair="${a#*=}"
                    if [[ "$pair" == *:* && "$pair" != *";"* ]]; then
                        src="${pair%%:*}"; dst="${pair#*:}"
                        [[ "$src" != /* ]] && pair="$UTILS_DIR/$src:$dst"
                    fi
                    out+=("$pfx=$pair"); i=$((i + 1)) ;;
                --icon|--manifest|--version-file)
                    next="${in[i + 1]:-}"
                    [[ "$next" != /* && -n "$next" && -f "$UTILS_DIR/$next" ]] && next="$UTILS_DIR/$next"
                    if [[ -n "$next" ]]; then out+=("$a" "$next"); i=$((i + 2)); else out+=("$a"); i=$((i + 1)); fi ;;
                --icon=*|--manifest=*|--version-file=*)
                    pfx="${a%%=*}"; next="${a#*=}"
                    [[ "$next" != /* && -f "$UTILS_DIR/$next" ]] && next="$UTILS_DIR/$next"
                    out+=("$pfx=$next"); i=$((i + 1)) ;;
                *) out+=("$a"); i=$((i + 1)) ;;
            esac
        done
        pyi_args=("${out[@]}")
    }
    fix_paths

    # cd в папку исходников, чтобы PyInstaller увидел соседние модули,
    # которые утилита импортирует (общие хелперы и т.п.)
    (
        cd "$UTILS_DIR"
        "$PYTHON" -m PyInstaller "${pyi_args[@]}" "$src"
    )

    # На macOS PyInstaller с --windowed собирает .app-бандл, а не отдельный
    # исполняемый файл, поэтому результат переносим как папку.
    app="$tmp/dist/$name.app"
    if [[ -d "$app" ]]; then
        mkdir -p "$DEST_DIR"
        rm -rf "$DEST_DIR/$name.app"
        mv -f "$app" "$DEST_DIR/"
        msg "Готово: $DEST_DIR/$name.app ($(du -sh "$DEST_DIR/$name.app" | cut -f1))"
        return 0
    fi

    bin="$tmp/dist/$name"
    [[ -s "$bin" ]] || die "Сборка не удалась: бинарник не создан или пустой"

    # -------------------- Перенос результата -------------------
    mkdir -p "$DEST_DIR"
    mv -f "$bin" "$DEST_DIR/$name"
    chmod +x "$DEST_DIR/$name"

    msg "Готово: $DEST_DIR/$name ($(du -h "$DEST_DIR/$name" | cut -f1))"
}

total=${#selected_files[@]}
built=0
failed=0
failed_list=""

for file in "${selected_files[@]}"; do
    if ( build_one "$file" ); then
        built=$((built + 1))
    else
        failed=$((failed + 1))
        failed_list="${failed_list}${file%.py} "
        warn "Не удалось собрать: ${file%.py}"
    fi
done

if (( total > 1 )); then
    if (( failed == 0 )); then
        msg "Готово: собрано $built из $total"
    else
        warn "Собрано $built из $total, с ошибками: $failed_list"
    fi
fi

(( failed == 0 )) || exit 1
