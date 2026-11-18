import os

os.environ["PYSTRAY_BACKEND"] = "appindicator"

import subprocess

import pystray
from PIL import Image, ImageDraw


def launch_app(app):
    subprocess.Popen([app])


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


menu = pystray.Menu(
    pystray.MenuItem(
        "book_description_correct",
        lambda icon, item: launch_app(
            "/home/nikolay/bin/utils/book_description_correct"
        ),
    ),
    pystray.MenuItem(
        "case_converter",
        lambda icon, item: launch_app("/home/nikolay/bin/utils/case_converter"),
    ),
    pystray.MenuItem(
        "pdf_image_extractor",
        lambda icon, item: launch_app("/home/nikolay/bin/utils/pdf_image_extractor"),
    ),
    pystray.MenuItem(
        "translit_converter",
        lambda icon, item: launch_app("/home/nikolay/bin/utils/translit_converter"),
    ),
    pystray.MenuItem(
        "unicode_escape",
        lambda icon, item: launch_app("/home/nikolay/bin/utils/unicode_escape"),
    ),
    pystray.MenuItem(
        "m3u8_downloader",
        lambda icon, item: launch_app("/home/nikolay/bin/utils/m3u8_downloader"),
    ),
    pystray.MenuItem("Exit", on_exit),
)

tray = pystray.Icon("Launcher", make_icon(), "System Tray Launcher", menu)
tray.run()
