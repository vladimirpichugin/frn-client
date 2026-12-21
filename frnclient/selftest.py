"""Exercise the packaged client on a synthetic 440 Hz tone without any real audio I/O."""

import math
import tkinter as tk
from array import array
from contextlib import closing
from time import monotonic, sleep

from .codec import Decoder, Encoder
from .controller import Controller
from .window import Window


class _Sound:
    def __init__(self, push, error):
        self.push = push
        self.received = []
        self.recording = False

    def start_input(self, name):
        self.recording = True

    def stop_input(self):
        if self.recording:
            self.recording = False
            self.push(self.frame, 0.5)

    def play(self, frame, name):
        self.received.append(frame)
        return 0.5

    def stop_output(self):
        pass

    def close(self):
        self.stop_input()


def check(folder, port):
    pcm = array("h", (round(15000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(1600)))
    with closing(Encoder()) as encoder, closing(Decoder()) as decoder:
        frame = encoder.encode(pcm.tobytes())
        decoded = array("h", decoder.decode(frame))
        if len(frame) != 325 or len(decoded) != 1600 or max(decoded) < 500:
            return 1
    sounds = []

    def factory(push, error):
        sound = _Sound(push, error)
        sound.frame = frame
        sounds.append(sound)
        return sound

    root = tk.Tk()
    root.withdraw()
    failures = []
    root.report_callback_exception = lambda *exc: failures.append(exc[0])
    control = Controller(folder / "settings.json", audio_factory=factory)
    control.settings.callsign = "FRN Test"
    control.settings.net = "Echo"
    control.settings.reconnect = False
    if port:
        control.settings.port = port
    ui = Window(root, control)

    def wait_for(condition):
        deadline = monotonic() + 8
        while monotonic() < deadline and not failures:
            root.update()
            if condition():
                return True
            sleep(0.01)
        return False

    try:
        for page in ("Подключение", "Звук", "Диагностика", "Эфир"):
            ui.navigate(page)
            root.update_idletasks()
        if port:
            ui.connect.invoke()
            if not wait_for(lambda: ui.air.online and ui.air.room == "Echo" and ui.air.users):
                return 1
            ui.air.press("mouse")
            if not wait_for(lambda: ui.air.transmitting):
                return 1
            ui.air.release()
            if not wait_for(lambda: sounds[-1].received == [frame]):
                return 1
        return int(bool(failures))
    finally:
        ui.close()
