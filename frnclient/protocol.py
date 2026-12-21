"""FRN 2014000 stream framing. No web content returned by a peer is executed."""

import asyncio
import html
import re
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass

from .catalog import UNKNOWN, country_label, country_name
from .settings import Settings, clean, endpoint

SYSMAN = ("sysman.freeradionetwork.eu", 10025)
VERSION = "2014000"
FRAME_SIZE = 325
MAX_LINE = 16384
MAX_ITEMS = 4096
MAX_LIST_BYTES = 2_097_152
ROLES = {"OK", "ADMIN", "OWNER", "NETOWNER"}
MODERATION = {"mute": "MC", "unmute": "UM", "block": "BC", "unblock": "UC", "kick": "KC"}


class ProtocolError(Exception):
    """Invalid or unsupported data. Do not retry until the operator changes settings."""


class LoginError(ProtocolError):
    pass


@asynccontextmanager
async def connection(host: str, port: int):
    async with asyncio.timeout(10):
        reader, writer = await asyncio.open_connection(host, port, limit=MAX_LINE)
    try:
        yield reader, writer
    finally:
        writer.close()
        try:
            async with asyncio.timeout(1):
                await writer.wait_closed()
        except OSError:
            pass


def encode(value: str, encoding: str) -> bytes:
    try:
        return (value + "\r\n").encode(encoding)
    except UnicodeEncodeError:
        raise ValueError("Выбранная кодировка не поддерживает введённые символы.") from None


def command(name: str, encoding: str, **fields: str) -> bytes:
    body = "".join(f"<{key}>{clean(value, key, 1024)}</{key}>" for key, value in fields.items())
    return encode(f"{name}:{body}", encoding)


def login(settings: Settings, password: str) -> bytes:
    settings.validate(joining=True)
    clean(password, "Пароль", 256)
    return command(
        "CT",
        settings.encoding,
        VX=VERSION,
        EA=settings.email,
        PW=password,
        ON=settings.callsign,
        CL="1" if settings.gateway else "2",
        BC=settings.band if settings.gateway else "PC Only",
        DS=settings.description,
        NN=settings.country,
        CT=settings.city,
        NT=settings.net,
    )


def text_packet(text: str, target: str, encoding: str):
    clean(target, "Участник", 128)
    if target and target.strip() in {"", "0", "-1"}:
        raise ValueError("Этот адрес зарезервирован для общей рассылки.")
    if not text.strip() or not text.isprintable() or len(text) > 512:
        raise ValueError("Введите до 512 знаков без переносов строк.")
    text = html.escape(text, quote=False)
    if len(text) > 1024:
        raise ValueError("Слишком длинное сообщение.")
    return command("TM", encoding, ID=target, MS=text)


def tag(line: str, key: str, default="") -> str:
    _, found, rest = line.partition(f"<{key}>")
    if found:
        value, closing, _ = rest.partition(f"</{key}>")
        if closing:
            return html.unescape(value)
    return default


def plain(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]{0,512}>", "", value)).strip()


async def line(reader: asyncio.StreamReader, encoding: str) -> str:
    try:
        raw = await reader.readline()
    except ValueError:
        raise ProtocolError("Слишком длинная строка FRN.") from None
    if not raw.endswith(b"\n"):
        raise ConnectionError("Сервер закрыл соединение.")
    if len(raw) > MAX_LINE:
        raise ProtocolError("Слишком длинная строка FRN.")
    return raw.removesuffix(b"\n").removesuffix(b"\r").decode(encoding, errors="replace")


async def count(reader, limit=MAX_ITEMS) -> int:
    text = await line(reader, "ascii")
    if len(text) > 6 or not text.isdecimal() or int(text) > limit:
        raise ProtocolError("Недопустимый размер списка FRN.")
    return int(text)


async def welcome(reader, settings: Settings):
    version = await line(reader, "ascii")
    if not version.isdecimal() or not 6 <= len(version) <= 9:
        raise ProtocolError("Сервер не ответил по протоколу FRN.")
    reply = await line(reader, settings.encoding)
    # MT can contain arbitrary HTML, including strings resembling protocol tags.
    fields = reply.rpartition("</MT>")[2]
    role = tag(fields, "AL").strip().upper()
    if role not in ROLES:
        reasons = {
            "BLOCK": "Вход в эту сеть заблокирован.",
            "WRONG": "Не удалось войти. Проверьте сеть, почту и пароль.",
            "FULL": "В сети нет свободных мест.",
        }
        raise LoginError(reasons.get(role, "Сервер не разрешил вход в сеть."))
    return {
        "net": tag(fields, "NT") or settings.net,
        "role": role,
        "motd": plain(tag(reply, "MT"))[:1024],
        "id": tag(fields, "ID"),
        "version": tag(fields, "SV") or version,
    }


def station(raw: str) -> dict:
    status = tag(raw, "S")
    return {
        "id": tag(raw, "ID")[:128],
        "name": tag(raw, "ON")[:256],
        "type": tag(raw, "CL"),
        "band": tag(raw, "BC"),
        "country": tag(raw, "NN"),
        "city": tag(raw, "CT"),
        "description": tag(raw, "DS"),
        "status": int(status) if status in ("0", "1", "2") else 0,
        "muted": tag(raw, "M").lower() in {"1", "true", "yes"},
    }


@dataclass(frozen=True, slots=True)
class Packet:
    kind: int
    index: int = 0
    data: bytes = b""
    rows: tuple[str, ...] = ()


async def read_packet(reader: asyncio.StreamReader, encoding: str) -> Packet:
    kind = (await reader.readexactly(1))[0]
    if kind > 10:
        raise ProtocolError(f"Неизвестный тип пакета FRN ({kind}).")
    index = int.from_bytes(await reader.readexactly(2), "big") if 1 <= kind <= 3 else 0
    if kind == 2:
        return Packet(kind, index, await reader.readexactly(FRAME_SIZE))
    if kind < 3:
        return Packet(kind, index)
    left = MAX_LIST_BYTES
    rows = []
    for _ in range(await count(reader)):
        row = await line(reader, encoding)
        left -= len(row.encode("utf-8"))
        if left < 0:
            raise ProtocolError("Список FRN превышает допустимый объём.")
        rows.append(row)
    return Packet(kind, index, rows=tuple(rows))


def account_packet(settings: Settings) -> bytes:
    """Explicit IG registration/recovery. Never include a password, token or server address."""
    settings.validate()
    if not settings.dynamic or not settings.callsign.strip():
        raise ValueError("Введите позывной или имя и выберите динамический пароль FRN.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", settings.email):
        raise ValueError("Укажите почту для ответа FRN.")
    if settings.gateway and not settings.band.strip():
        raise ValueError("Укажите канал радиошлюза.")
    return command(
        "IG",
        settings.encoding,
        ON=settings.callsign,
        EA=settings.email,
        BC=settings.band if settings.gateway else "PC Only",
        DS=settings.description,
        NN=settings.country,
        CT=settings.city,
    )


async def request_account(packet: bytes):
    async with asyncio.timeout(12), connection(*SYSMAN) as (reader, writer):
        writer.write(packet)
        await writer.drain()
        reply = await line(reader, "ascii")
        if reply == "NU":
            raise LoginError("Эти данные уже используются другой учётной записью FRN.")
        if reply != "OK":
            raise LoginError("Менеджер FRN отклонил запрос. Проверьте данные профиля.")


async def dynamic_password(settings: Settings, password: str) -> str:
    if not settings.email or not password:
        raise LoginError("Для динамического пароля укажите почту и пароль FRN.")
    async with asyncio.timeout(12), connection(*SYSMAN) as (reader, writer):
        writer.write(command("DP", settings.encoding, EA=settings.email, PW=password))
        await writer.drain()
        token = await line(reader, settings.encoding)
        if not token or token == "-" or "\ufffd" in token:
            raise LoginError("Менеджер FRN не выдал динамический пароль.")
        return clean(token, "Динамический пароль", 256)


async def directory(encoding: str) -> list[dict]:
    results = []
    async with asyncio.timeout(20), connection(*SYSMAN) as (reader, writer):
        writer.write(b"SM\r\n")
        await writer.drain()
        total = 0
        for _ in range(await count(reader, 2048)):
            address = await line(reader, encoding)
            host, _, number = address.rpartition(" - Port: ")
            host, number = host.strip(), number.strip()
            port = int(number) if number.isdecimal() and len(number) <= 5 else 0
            start = len(results)
            countries = Counter()
            for _ in range(await count(reader)):
                net = await line(reader, encoding)
                users = await count(reader)
                total += 1 + users
                if total > 50000:
                    raise ProtocolError("Слишком большой каталог FRN.")
                for _ in range(users):
                    country = country_label(tag(await line(reader, encoding), "NN"))
                    if country:
                        countries[country] += 1
                try:
                    endpoint(host, port, net)
                except ValueError:
                    continue
                results.append(dict(host=host, port=port, net=net, count=users))
            # Participant countries are a hint for the whole server, never a physical location.
            if countries and len(results) > start and country_name(results[start]) == UNKNOWN:
                country, votes = countries.most_common(1)[0]
                if votes * 2 > countries.total():
                    for row in results[start:]:
                        row.update(country=country, country_source="participants")
    return results
