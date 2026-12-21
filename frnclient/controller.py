"""Thread-safe bridge between Tk and a single asyncio connection loop."""

import asyncio
import logging
from collections import deque
from dataclasses import replace
from pathlib import Path
from threading import Event, Thread

from . import protocol as wire
from .catalog import DirectoryTimings, endpoint_key
from .session import Session
from .settings import Settings, clean, endpoint

log = logging.getLogger("frnclient")


def _reason(exc):
    if isinstance(exc, (wire.ProtocolError, ValueError)):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "Сервер не ответил вовремя."
    if isinstance(exc, ConnectionRefusedError):
        return "Сервер отклонил соединение. Проверьте адрес и порт."
    if isinstance(exc, (asyncio.IncompleteReadError, ConnectionError)):
        return "Соединение с сервером прервано."
    # Never log wire buffers, credentials, or traceback locals.
    return f"Ошибка подключения ({type(exc).__name__}). Проверьте адрес сервера и сеть."


class Controller:
    def __init__(self, path: Path, *, audio_factory=None):
        self.path = path
        self.settings = Settings.load(path)
        if audio_factory is None:
            from .audio import Audio

            audio_factory = Audio
        self._factory = audio_factory
        self._events = deque(maxlen=512)
        self._ready = Event()
        self._closed = False
        self._task = self._lookup = self._account = self._session = None
        self._timings = DirectoryTimings()
        self._measure = None
        self._latencies = deque()
        self._active_encoding = "utf-8"
        self._thread = Thread(target=self._worker, name="FRN network", daemon=True)
        self._thread.start()
        self._ready.wait()

    def _worker(self):
        asyncio.run(self._serve(), loop_factory=asyncio.SelectorEventLoop)

    async def _serve(self):
        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self._ready.set()
        await self._stop.wait()
        pending = [
            task for task in (self._task, self._lookup, self._account, self._measure) if task
        ]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    def _post(self, action, *args):
        if not self._closed:
            self._loop.call_soon_threadsafe(action, *args)

    def _event(self, kind, data):
        if kind in ("log", "error"):
            log.log(logging.INFO if kind == "log" else logging.WARNING, "%s", data)
        self._events.append((kind, data))

    def poll(self):
        for _ in range(len(self._events)):
            yield self._events.popleft()
        # Coalesce results once per Tk tick without crowding out audio/session events.
        queue = self._latencies
        batch = {}
        while queue and queue[0] is not None:
            key, delay = queue.popleft()
            batch[key] = delay
        if batch:
            yield "latency", batch
        if queue is self._latencies and queue and queue[0] is None:
            queue.popleft()
            yield "latency", {}

    def save(self, *, update_audio=True):
        self.settings.save(self.path)
        if update_audio:
            self._post(self._update, Settings(**self.settings.connection()))

    def _update(self, values):
        if self._session:
            try:
                self._session.update_audio(values)
            except OSError as exc:
                self._event("error", f"Не удалось изменить настройки звука. {exc}")

    @staticmethod
    def devices():
        from .audio import devices

        return devices()

    def directory(self):
        self.cancel_measure()
        self._post(self._lookup_start, self.settings.encoding)

    def _lookup_start(self, encoding):
        if not self._lookup or self._lookup.done():
            self._lookup = asyncio.create_task(self._directory(encoding))

    async def _directory(self, encoding):
        try:
            rows = await wire.directory(encoding)
        except (OSError, ValueError, wire.ProtocolError, asyncio.IncompleteReadError) as exc:
            # Keep the last successful list visible and eligible for a retry.
            self._event("error", "Каталог FRN. " + _reason(exc))
        else:
            self._timings.load(rows)
            self._event("directory", rows)

    def measure_directory(self, rows):
        self.cancel_measure()
        keys = tuple(dict.fromkeys(endpoint_key(row) for row in rows))
        self._post(self._start_measure, keys, self._latencies)

    def cancel_measure(self):
        # A previous dialog can still have pending network callbacks or unconsumed results.
        self._latencies = deque()
        self._post(self._cancel_measure)

    def _cancel_measure(self):
        if self._measure:
            self._measure.cancel()
            self._measure = None

    def _start_measure(self, keys, queue):
        if queue is not self._latencies:
            return
        if self._lookup and not self._lookup.done():
            queue.append(None)
            return
        self._measure = asyncio.create_task(self._measure_directory(keys, queue))

    async def _measure_directory(self, keys, queue):
        try:
            await self._timings.measure(keys, queue.append)
        except Exception:
            if queue is self._latencies:
                self._event("error", "Каталог FRN. Не удалось измерить задержку серверов.")
        finally:
            queue.append(None)

    def request_account(self, profile):
        self._post(self._account_start, wire.account_packet(profile))

    def _account_start(self, packet):
        if self._task or (self._account and not self._account.done()):
            self._event("error", "Дождитесь окончания сеанса или предыдущего запроса FRN.")
            return
        self._account = asyncio.create_task(self._request_account(packet))

    async def _request_account(self, packet):
        try:
            await wire.request_account(packet)
        except (OSError, ValueError, wire.ProtocolError, asyncio.IncompleteReadError) as exc:
            self._event("error", "Запрос пароля FRN. " + _reason(exc))
        else:
            self._event("account", "Менеджер FRN принял запрос. Проверьте почту и папку «Спам».")

    def connect(self, password=""):
        # A session only needs the chosen connection, never the other saved accounts.
        settings = Settings(**self.settings.connection())
        settings.validate(joining=True)
        clean(password, "Пароль", 256)
        if settings.dynamic and not (settings.email and password):
            raise ValueError("Для динамического пароля укажите почту и основной пароль FRN.")
        wire.login(settings, "" if settings.dynamic else password)
        if settings.gateway:
            inputs, outputs = self.devices()
            if settings.input_device not in inputs or settings.output_device not in outputs:
                raise ValueError("Устройство радиошлюза недоступно. Проверьте вход и выход.")
        self._active_encoding = settings.encoding
        self._post(self._start, settings, password, 0)

    def disconnect(self):
        self._post(self._disconnect)

    def _disconnect(self):
        if self._task:
            self._task.cancel()
        self._task = self._session = None
        self._event("state", "disconnected")
        self._event("log", "Отключено.")

    def _start(self, settings, password, status):
        # Wait for the previous microphone and TCP socket to close before a new login.
        previous = self._task
        if previous:
            previous.cancel()
        self._session = None
        self._task = asyncio.create_task(self._run(settings, password, status, previous))

    async def _run(self, settings, password, status, previous):
        try:
            if previous:
                await asyncio.gather(previous, return_exceptions=True)
            delay = 1
            while True:
                self._event("state", "connecting")
                session = Session(settings, password, self._event, self._factory, status)
                self._session = session
                try:
                    await session.run()
                    return
                except (OSError, asyncio.IncompleteReadError) as exc:
                    self._event("error", _reason(exc))
                    if settings.gateway or not settings.reconnect:
                        return
                except (ValueError, wire.ProtocolError) as exc:
                    self._event("error", _reason(exc))
                    return
                if session.role:
                    delay = 1
                status = session.status
                self._event("state", "retrying")
                self._event("log", f"Повторное подключение через {delay} с.")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
        except Exception as exc:
            self._event("error", f"Ошибка сеанса ({type(exc).__name__}).")
        finally:
            if self._task is asyncio.current_task():
                self._task = self._session = None
                self._event("state", "disconnected")

    def switch_net(self, net):
        endpoint(self.settings.host, self.settings.port, net)
        # Only a successful session event changes the next network in the form.
        self._post(self._command, "switch", net)

    def ptt(self, pressed):
        self._post(self._command, "ptt", bool(pressed))

    def send_text(self, text, target_id=""):
        wire.text_packet(text, target_id, self._active_encoding)
        self._post(self._command, "text", text, target_id)

    def set_status(self, status):
        if type(status) is not int or status not in (0, 1, 2):
            raise ValueError("Выберите статус.")
        self._post(self._command, "status", status)

    def moderate(self, action, target_id):
        if action not in wire.MODERATION:
            raise ValueError("Неизвестная команда модерации.")
        clean(target_id, "Участник")
        self._post(self._command, "moderate", action, target_id)

    def _command(self, op, *args):
        link = self._session
        if link is None or link.radio is None:
            if op != "ptt" or args[0]:
                self._event("error", "Сначала подключитесь к серверу.")
            return
        try:
            if op == "switch":
                # Never redirect the current password to edited host/port fields.
                self._start(replace(link.settings, net=args[0]), link.password, link.status)
            elif op == "ptt":
                link.radio.ptt(*args)
                if args[0] and not link.radio.held:
                    self._event("tx", False)
            elif op == "text":
                link.send_text(*args)
            elif op == "status":
                link.set_status(*args)
            elif op == "moderate":
                link.moderate(*args)
        except (ValueError, OSError) as exc:
            if op == "ptt":
                self._event("tx", False)
            self._event("error", str(exc))

    def close(self):
        if not self._closed:
            self._post(self._stop.set)
            self._closed = True
            self._thread.join(timeout=4)
