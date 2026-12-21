"""Half-duplex PTT and VOX. All decisions about transmitting run on the network loop."""

from collections import deque
from contextlib import suppress
from time import monotonic

from .protocol import FRAME_SIZE

TX_REQUEST = b"TX0\r\n"
RX = b"RX0\r\n"
VOICE = b"TX1\r\n"


class Radio:
    def __init__(self, settings, audio_factory, send, event):
        self.settings = settings
        self.send = send
        self.event = event
        self.incoming = deque(maxlen=8)
        self.errors = deque(maxlen=1)
        self.audio = audio_factory(
            lambda frame, peak: self.incoming.append((frame, peak)), self.errors.append
        )
        self.status = 0
        self.muted = False
        self.listening = False
        self.held = False
        self.vox = False
        self.granted = False
        self.pending = False
        self.finishing = False
        self.backlog = deque(maxlen=8)
        self.lead = None
        self.until = 0.0
        self.start = 0.0
        self.last_loud = 0.0
        self.rx_until = 0.0
        self.retry_output = 0.0
        self.retry_input = 0.0
        self.peak = 0.0
        self.configure(settings)

    @property
    def busy(self):
        return self.pending or self.granted

    def configure(self, settings):
        old = self.settings
        if settings.input_device != old.input_device or settings.vox != old.vox:
            self.abort()
        if settings.output_device != old.output_device or not settings.output_volume:
            self.audio.stop_output()
            self.retry_output = 0
        self.settings = settings
        self.audio.input_volume = settings.input_volume
        self.audio.output_volume = settings.output_volume
        self.retry_input = 0

    def _listen(self):
        if not self.listening:
            self.incoming.clear()
            self.audio.start_input(self.settings.input_device)
            self.listening = True

    def _pause(self):
        if self.listening:
            self.listening = False
            self.audio.stop_input()
        self.lead = None

    def _request(self):
        if not self.busy:
            self.audio.stop_output()
            self.send(TX_REQUEST)
            self.pending = True
            self.start = monotonic()
            self.event("log", "Запрошена передача.")

    def ptt(self, pressed: bool):
        if self.held == pressed:
            return
        if pressed:
            if self.muted or self.status:
                self.event("error", "Передача отключена. Проверьте статус и права в сети.")
                return
            if monotonic() < self.rx_until:
                self.event("error", "Сеть занята. Дождитесь окончания передачи.")
                return
            self._listen()
            self.held = True
            self.finishing = False
            self._request()
        else:
            self.held = False
            # The capture thread finishes its partial GSM block before stop_input returns.
            self._pause()
            self._drain(manual=True)
            self.finish()

    def _push(self, frame):
        if self.granted:
            self.send(VOICE + frame)
        elif self.pending:
            self.backlog.append(frame)

    def grant(self):
        if self.granted:
            return
        if not self.pending:
            self.send(RX)
            return
        self.pending = False
        self.granted = True
        self.event("tx", True)
        while self.backlog:
            self._push(self.backlog.popleft())
        if self.finishing:
            self.finish()

    def finish(self):
        if self.pending and self.backlog:
            self.finishing = True
            return
        self.abort()

    def abort(self):
        self._pause()
        self.incoming.clear()
        self.backlog.clear()
        busy = self.busy
        self.held = self.vox = self.pending = self.granted = self.finishing = False
        self.until = monotonic() + 0.4
        if busy:
            self.event("tx", False)
            self.event("level", (0.0, 0.0))
            self.send(RX)

    def receive(self, data: bytes):
        if self.busy:
            self.abort()
        now = monotonic()
        self.rx_until = now + (1.5 if self.settings.gateway else 0.45)
        if self.status == 2 or now < self.retry_output:
            return
        self._pause()
        self.incoming.clear()
        try:
            self.peak = self.audio.play(data, self.settings.output_device)
        except OSError as exc:
            self.retry_output = now + 3
            self.event("error", f"Не удалось воспроизвести звук. {exc}")
        else:
            self.event("level", (self.peak, 0.0))

    def _drain(self, *, manual=False):
        while self.incoming:
            frame, level = self.incoming.popleft()
            if len(frame) != FRAME_SIZE:
                raise OSError("Неверная длина звукового кадра.")
            self.event("level", (0.0, level))
            if manual or self.held:
                self._push(frame)
                continue
            if not self.settings.vox or self.finishing or not self.listening:
                continue
            now = monotonic()
            if level * 100 >= self.settings.threshold:
                self.last_loud = now
                if not self.vox:
                    self._request()
                    self.vox = True
                    if self.lead is not None:
                        self._push(self.lead)
                        self.lead = None
            if self.vox:
                self._push(frame)
                if now - self.last_loud >= 0.6:
                    self.finish()
            else:
                self.lead = frame

    def tick(self):
        now = monotonic()
        if self.errors:
            self.abort()
            self.retry_input = now + 5
            self.event("error", f"Микрофон остановлен. {self.errors.popleft()}")
        if self.peak and now >= self.rx_until:
            self.peak = 0.0
            self.event("level", (0.0, 0.0))
        if self.muted or self.status:
            if self.listening or self.busy:
                self.abort()
            return
        if self.busy and now - self.start > (3 if self.pending else 180):
            self.event(
                "error",
                "Нет разрешения на передачу." if self.pending else "Достигнут лимит передачи.",
            )
            self.abort()
            self.retry_input = now + 3
        if (
            self.settings.vox
            and not self.listening
            and not self.finishing
            and now >= max(self.until, self.rx_until, self.retry_input)
        ):
            try:
                self._listen()
            except OSError as exc:
                self.event("error", f"Не удалось запустить VOX. {exc}")
                self.retry_input = now + 5
        self._drain()

    def close(self):
        try:
            with suppress(OSError):
                self.abort()
        finally:
            self.audio.close()
