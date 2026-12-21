"""FRN Client for Windows. Start with --self-test to use only temporary data."""

import argparse
import logging
import os
import tkinter as tk
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import messagebox

from frnclient import __version__
from frnclient.controller import Controller
from frnclient.dpi import enable_dpi_awareness
from frnclient.window import Window

log = logging.getLogger("frnclient")


def run(folder: Path) -> int:
    root = tk.Tk()
    root.withdraw()
    controller = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        log.setLevel(logging.INFO)
        try:
            log.addHandler(
                RotatingFileHandler(
                    folder / "client.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
                )
            )
        except OSError:
            log.addHandler(logging.NullHandler())
        log.info("FRN Client %s, Tk %s", __version__, root.tk.call("info", "patchlevel"))
        controller = Controller(folder / "settings.json")
        Window(root, controller)

        def callback_error(kind, error, tb):
            # A broken control must not leave the microphone transmitting.
            controller.disconnect()
            log.error("Ошибка интерфейса (%s).", kind.__name__)
            messagebox.showerror(
                "FRN Client", "Ошибка интерфейса. Соединение закрыто.", parent=root
            )

        root.report_callback_exception = callback_error
        root.deiconify()
        root.mainloop()
        return 0
    except Exception as exc:
        log.error("Ошибка запуска (%s).", type(exc).__name__)
        messagebox.showerror(
            "FRN Client",
            f"Ошибка запуска ({type(exc).__name__}). Проверьте файлы в {folder}.",
            parent=root,
        )
        return 1
    finally:
        if controller:
            controller.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Клиент Free Radio Network")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--self-test", action="store_true", help="Проверить Tk и GSM без микрофона")
    parser.add_argument("--test-port", type=int, help="Дополнительно проверить Echo на localhost")
    args = parser.parse_args()
    enable_dpi_awareness()
    if args.self_test:
        from frnclient.selftest import check

        with TemporaryDirectory() as directory:
            return check(Path(directory), args.test_port)
    return run(Path(os.environ["LOCALAPPDATA"]) / "FRNClient")


if __name__ == "__main__":
    raise SystemExit(main())
