import json
import os
import subprocess
import sys
from functools import partial
from pathlib import Path

# pystray на Linux использует appindicator, на macOS и Windows —
# штатный backend, поэтому переменную выставляем только для Linux.
if sys.platform.startswith("linux"):
    os.environ.setdefault("PYSTRAY_BACKEND", "appindicator")

import pystray
from PIL import Image, ImageDraw

CONFIG_PATH = Path(
    os.environ.get("UTILS_CONFIG", Path(__file__).with_name("utils.json"))
)


def config_path() -> Path:
    """Путь к конфигу: $UTILS_CONFIG или $XDG_CONFIG_HOME/utils-launcher/utils.json."""
    env = os.environ.get("UTILS_CONFIG")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(xdg) / "utils-launcher" / "utils.json"


CONFIG_PATH = config_path()


def load_config() -> dict:
    if not CONFIG_PATH.is_file():
        print(f"Конфиг не найден: {CONFIG_PATH}", file=sys.stderr)
        print(
            "Создайте файл, например:\n"
            "{\n"
            '  "title": "System Tray Launcher",\n'
            '  "utils": [\n'
            '    {"name": "case_converter", "path": "~/bin/utils/case_converter"}\n'
            "  ]\n"
            "}",
            file=sys.stderr,
        )
        sys.exit(1)
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def reload_config(icon, item):
    icon.menu = build_menu(load_config())
    icon.update_menu()


def launch_app(app: str) -> None:
    target = Path(os.path.expanduser(app))
    try:
        if sys.platform == "darwin" and target.suffix == ".app":
            subprocess.Popen(["open", "-n", str(target)])
        else:
            subprocess.Popen([str(target)])
    except FileNotFoundError:
        # Можно заменить на pystray-уведомление, но для простоты — в stderr
        print(f"Не найден исполняемый файл: {target}", file=sys.stderr)
    except Exception as e:
        print(f"Ошибка запуска {target}: {e}", file=sys.stderr)


def make_icon() -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Синий цвет фона, как в Telegram (#0088CC)
    color = (0, 136, 204, 255)
    draw.ellipse((4, 4, size - 4, size - 4), fill=color)

    white = (255, 255, 255, 255)
    w = 6  # толщина линии

    # Левая вертикальная стойка буквы U
    draw.line((24, 18, 24, 40), fill=white, width=w)
    # Правая вертикальная стойка буквы U
    draw.line((40, 18, 40, 40), fill=white, width=w)
    # Нижняя дуга буквы U (полукруг, открытый вверх)
    draw.arc((21, 27, 43, 49), start=0, end=180, fill=white, width=w)

    return img


def on_exit(icon, item):
    icon.stop()


def build_menu(config: dict) -> pystray.Menu:
    items = []
    for entry in config.get("utils", []):
        path = entry["path"]
        name = entry.get("name") or Path(path).name
        # Привязываем path через аргумент по умолчанию, чтобы не было late-binding
        items.append(
            pystray.MenuItem(
                name,
                partial(_launch_cb, path=path),
            )
        )

    items.append(pystray.Menu.SEPARATOR)

    items.append(pystray.MenuItem("Reload config", reload_config))

    items.append(pystray.Menu.SEPARATOR)

    items.append(pystray.MenuItem("Exit", on_exit))
    return pystray.Menu(*items)


def _launch_cb(icon, item, *, path: str) -> None:
    launch_app(path)


def main() -> None:
    config = load_config()
    title = config.get("title", "Utils Tray Launcher")
    tray = pystray.Icon("Utils Launcher", make_icon(), title, build_menu(config))
    tray.run()


if __name__ == "__main__":
    main()
