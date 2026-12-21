"""One FRN room. The network loop owns both the socket and the sound devices."""

import asyncio
from contextlib import suppress
from dataclasses import replace
from time import monotonic

from . import protocol as wire
from .radio import RX, Radio
from .settings import format_address

_NOTICES = {
    "TX unavailable": "Передача сейчас недоступна.",
    "TX timeout": "Сервер остановил передачу по таймеру.",
    "Muted": "Администратор отключил передачу.",
    "Unknown recipient": "Получатель покинул сеть.",
    "Admin access required": "Необходимы права администратора.",
    "Protected account": "Учетная запись защищена от изменений.",
    "Access denied": "Недостаточно прав.",
}


class Session:
    def __init__(self, settings, password, event, audio_factory, status=0):
        self.settings = settings
        self.password = password
        self.event = event
        self.audio_factory = audio_factory
        self.status = status
        self.radio = None
        self.writer = None
        self.users = []
        self.speaker = ""
        self.identity = ""
        self.role = ""
        self.rooms = []
        self.last_rx = self.poll_at = 0.0

    def send(self, data: bytes):
        if not self.writer or self.writer.is_closing():
            raise ConnectionError("Соединение закрыто.")
        if self.writer.transport.get_write_buffer_size() > 65536:
            self.writer.close()
            raise ConnectionError("Сервер не успевает принимать данные.")
        self.writer.write(data)

    def update_audio(self, settings):
        if self.settings.gateway != settings.gateway or (
            self.settings.gateway
            and any(
                getattr(self.settings, k) != getattr(settings, k)
                for k in ("input_device", "output_device", "threshold", "vox", "band")
            )
        ):
            self.event("error", "Отключитесь для изменения настроек радиошлюза.")
            return
        for name in (
            "input_device",
            "output_device",
            "input_volume",
            "output_volume",
            "threshold",
            "vox",
            "reconnect",
        ):
            setattr(self.settings, name, getattr(settings, name))
        if self.radio:
            self.radio.configure(settings)

    async def run(self):
        config = self.settings
        password = self.password
        if config.dynamic:
            password = await wire.dynamic_password(config, password)
        async with wire.connection(config.host, config.port) as (reader, writer):
            self.writer = writer
            async with asyncio.timeout(12):
                self.send(wire.login(config, password))
                await writer.drain()
                info = await wire.welcome(reader, config)
            if config.gateway and info["net"].casefold() != config.net.casefold():
                raise wire.LoginError("Сервер изменил сеть. Подключение радиошлюза отменено.")
            self.identity = info["id"]
            self.role = info["role"]
            self.radio = Radio(replace(config), self.audio_factory, self.send, self.event)
            # Delay VOX until the initial station list has supplied our transmit rights.
            self.radio.muted = bool(self.identity)
            try:
                self.send(RX)
                self.send(b"P\r\n")
                if self.status:
                    self.set_status(self.status)
                self.event("state", "connected")
                self.event("session", info)
                self.event("status", self.status)
                address = format_address(config.host, config.port)
                self.event("log", f"Подключено к {address}, сеть «{info['net']}».")
                await self._receive(reader)
            finally:
                radio, self.radio = self.radio, None
                with suppress(OSError):
                    radio.close()
                self.writer = None

    async def _receive(self, reader):
        self.last_rx = monotonic()
        self.poll_at = self.last_rx + 1
        pending = None
        try:
            while True:
                if pending is None:
                    pending = asyncio.create_task(wire.read_packet(reader, self.settings.encoding))
                done, _ = await asyncio.wait([pending], timeout=0.035)
                now = monotonic()
                if done:
                    packet = pending.result()
                    pending = None
                    self.last_rx = now
                    self._handle(packet)
                    if packet.kind == 0:
                        self.poll_at = now + 0.05
                    elif packet.kind != 1 and not self.radio.granted:
                        self.send(b"P\r\n")
                        self.poll_at = now + 1
                self.radio.tick()
                # Many FRN servers send nothing back while this client is the speaker.
                if self.radio.granted:
                    self.last_rx = now
                elif now - self.last_rx > 18:
                    raise TimeoutError("Сервер не отвечает.")
                elif now >= self.poll_at:
                    self.send(b"P\r\n")
                    self.poll_at = now + 1
                if self.speaker and not self.radio.busy and now - self.last_rx > 1:
                    self._active(0)
                if self.writer.transport.get_write_buffer_size():
                    async with asyncio.timeout(3):
                        await self.writer.drain()
        finally:
            if pending is not None:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)

    def _active(self, index):
        uid = self.users[index - 1]["id"] if 0 < index <= len(self.users) else ""
        if self.speaker != uid:
            self.speaker = uid
            self.event("speaker", uid)

    def _handle(self, packet):
        kind, rows = packet.kind, packet.rows
        if kind == 0:
            self._active(0)
        elif kind == 1:
            self.radio.grant()
            self._active(packet.index)
        elif kind == 2:
            self._active(packet.index)
            self.radio.receive(packet.data)
        elif kind == 3:
            self.users = [wire.station(data) for data in rows]
            # Classic greetings can omit ID. Only infer it when the callsign is unique.
            if not self.identity:
                callsign = self.settings.callsign.strip().casefold()
                own = [u["id"] for u in self.users if u["name"].strip().casefold() == callsign]
                if len(own) == 1 and own[0]:
                    self.identity = own[0]
                    self.event("identity", self.identity)
            self.event("clients", self.users)
            self._active(packet.index)
            for user in self.users:
                if self.identity and user["id"] == self.identity:
                    self.radio.muted = user["muted"]
                    break
        elif kind == 4 and len(rows) >= 2:
            uid, raw = rows[:2]
            text = wire.plain(raw)
            if uid == "0":
                if self.radio.pending or raw == "TX timeout":
                    self.radio.abort()
                # Free-form notices can contain private text. Keep them out of the disk log.
                if raw in _NOTICES:
                    self.event("error", _NOTICES[raw])
                else:
                    self.event("chat", dict(sender="Сервер", text=text, private=True))
                return
            name = next((p["name"] for p in self.users if p["id"] == uid), uid)
            self.event(
                "chat", dict(sender=name, text=text, private=len(rows) > 2 and rows[2] == "P")
            )
        elif kind == 5:
            self.rooms = list(rows)
            self.event("nets", self.rooms)
        elif kind == 8 and self.role in {"ADMIN", "OWNER", "NETOWNER"}:
            self.event("blocked", [wire.tag(row, "ID", row) for row in rows])

    def set_status(self, status):
        if status:
            self.radio.abort()
        if status == 2:
            self.radio.audio.stop_output()
            self.event("level", (0, 0))
        self.radio.status = self.status = status
        self.send(f"ST:{status}\r\n".encode("ascii"))

    def send_text(self, text, target):
        recipient = next((p["name"] for p in self.users if p["id"] == target), None)
        if target and recipient is None:
            raise ValueError("Получатель уже покинул сеть.")
        if self.radio.muted:
            raise ValueError("В этой сети вам доступно только прослушивание.")
        self.send(wire.text_packet(text, target, self.settings.encoding))
        sender = f"Вы → {recipient}" if target else "Вы"
        self.event("chat", dict(sender=sender, text=text, private=bool(target)))

    def moderate(self, action, target):
        if self.role not in {"OWNER", "ADMIN", "NETOWNER"}:
            raise ValueError("Необходимы права администратора.")
        if not target or target == self.identity:
            raise ValueError("Выберите другого участника.")
        self.send(wire.command(wire.MODERATION[action], self.settings.encoding, ID=target))
