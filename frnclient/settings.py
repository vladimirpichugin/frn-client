"""Settings and named FRN registrations. Only DPAPI ciphertext may be persisted."""

import ipaddress
import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

ENCODINGS = ("utf-8", "cp1251", "latin-1")
PROFILE_FIELDS = (
    "host",
    "port",
    "net",
    "callsign",
    "email",
    "country",
    "city",
    "description",
    "encoding",
    "dynamic",
    "reconnect",
    "gateway",
    "band",
    "vox",
    "threshold",
    "input_device",
    "output_device",
    "input_volume",
    "output_volume",
)


def favorite_key(row):
    return row["host"].casefold(), row["port"], row["net"].casefold()


def clean(value: str, title: str, limit: int = 128) -> str:
    if (
        not isinstance(value, str)
        or len(value) > limit
        or any(c in value for c in "<>")
        or (value and not value.isprintable())
    ):
        raise ValueError(f"{title} — до {limit} знаков без скобок < > и управляющих символов.")
    return value


def endpoint(host: str, port: int, net: str) -> None:
    if not clean(host, "Сервер", 253) or any(c.isspace() or c in "/\\@?#" for c in host):
        raise ValueError("Укажите имя сервера или IP-адрес без порта и протокола.")
    if ":" in host:
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            raise ValueError("Укажите порт в отдельном поле.") from None
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Укажите номер порта от 1 до 65535.")
    if not clean(net, "Сеть", 64).strip():
        raise ValueError("Укажите сеть.")


def format_address(host: str, port: int | str) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def parse_address(text: str, current_net: str) -> dict:
    """Parse a copied server address before changing any connection fields."""
    address, separator, room = text.strip().partition("/")
    match = re.fullmatch(r"(?:\[([^\[\]]+)\]|([^:\[\]]+)):([0-9]{1,5})", address.rstrip(" "))
    if not match or (match[1] and ":" not in match[1]):
        raise ValueError("Скопируйте адрес с портом, например 127.0.0.1:10024 / Echo.")
    ipv6, hostname, number = match.groups()
    host = ipv6 or hostname
    port = int(number)
    net = room.strip(" ") if separator else current_net
    endpoint(host, port, net)
    return dict(host=host, port=port, net=net)


@dataclass(frozen=True)
class Profile:
    name: str
    connection: dict
    id: str = field(default_factory=lambda: uuid4().hex)
    protected: str = field(default="", repr=False)

    def validate(self):
        if not clean(self.name, "Имя профиля", 48).strip() or self.name.strip() != self.name:
            raise ValueError("Введите имя профиля без пробелов по краям.")
        if not isinstance(self.id, str) or not re.fullmatch(r"[a-f0-9]{32}", self.id):
            raise ValueError("Неверный идентификатор профиля.")
        if not isinstance(self.connection, dict) or set(self.connection) != set(PROFILE_FIELDS):
            raise ValueError("Неверные поля профиля.")
        if not isinstance(self.protected, str) or len(self.protected) > 16384:
            raise ValueError("Неверные данные сохранённого пароля.")
        Settings(**self.connection).validate()

    def scope(self):
        return dict(
            profile_id=self.id,
            **{key: self.connection[key] for key in ("host", "port", "email", "dynamic")},
        )


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 10024
    net: str = "Test"
    callsign: str = ""
    email: str = ""
    country: str = ""
    city: str = ""
    description: str = ""
    encoding: str = "utf-8"
    dynamic: bool = False
    reconnect: bool = True
    input_device: str = ""
    output_device: str = ""
    input_volume: int = 100
    output_volume: int = 100
    gateway: bool = False
    band: str = ""
    vox: bool = False
    threshold: int = 15
    favorites: list[dict] = field(default_factory=list)
    auto_ping: bool = False
    profiles: list[Profile] = field(default_factory=list, repr=False)
    active_profile: str = ""

    def connection(self):
        return {key: getattr(self, key) for key in PROFILE_FIELDS}

    def validate(self, *, joining=False) -> None:
        endpoint(self.host, self.port, self.net)
        clean(self.callsign, "Позывной", 80)
        clean(self.email, "Логин или почта", 254)
        clean(self.country, "Страна", 64)
        clean(self.city, "Город", 80)
        clean(self.description, "Описание", 160)
        clean(self.band, "Канал", 64)
        if joining and not self.callsign.strip():
            raise ValueError("Укажите позывной или имя.")
        if self.encoding not in ENCODINGS:
            raise ValueError("Неизвестная кодировка.")
        if any(
            type(x) is not bool
            for x in (self.dynamic, self.vox, self.reconnect, self.gateway, self.auto_ping)
        ):
            raise ValueError("Неверное значение переключателя.")
        if any(
            not isinstance(x, str) or len(x) > 1024 for x in (self.input_device, self.output_device)
        ):
            raise ValueError("Неверное имя звукового устройства.")
        if any(
            type(x) is not int or not 0 <= x <= 100 for x in (self.input_volume, self.output_volume)
        ):
            raise ValueError("Громкость должна быть от 0 до 100 %.")
        if joining and self.gateway:
            if not self.band.strip():
                raise ValueError("Укажите канал радиошлюза.")
            if not self.vox:
                raise ValueError("Включите VOX для радиошлюза.")
            if not self.input_device.strip() or not self.output_device.strip():
                raise ValueError("Выберите отдельные устройства входа и выхода радиошлюза.")
        if type(self.threshold) is not int or not 1 <= self.threshold <= 100:
            raise ValueError("Порог VOX должен быть от 1 до 100 %.")
        if not isinstance(self.favorites, list) or len(self.favorites) > 200:
            raise ValueError("В избранном можно сохранить до 200 сетей.")
        for item in self.favorites:
            if not isinstance(item, dict) or set(item) != {"host", "port", "net"}:
                raise ValueError("Неверная запись в избранном.")
            endpoint(**item)
        if not isinstance(self.profiles, list) or len(self.profiles) > 100:
            raise ValueError("Можно сохранить до 100 профилей.")
        names, ids = set(), set()
        for profile in self.profiles:
            if not isinstance(profile, Profile):
                raise ValueError("Неверный профиль.")
            profile.validate()
            name = profile.name.casefold()
            if name in names or profile.id in ids:
                raise ValueError("Профиль с таким именем уже существует.")
            names.add(name)
            ids.add(profile.id)
        if not isinstance(self.active_profile, str) or self.active_profile not in (ids or {""}):
            raise ValueError("Не найден выбранный профиль.")

    @classmethod
    def load(cls, path: Path):
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return cls()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Настройки должны быть объектом JSON.")
        values = {f.name: data[f.name] for f in fields(cls) if f.name in data}
        if "profiles" in values:
            raw_profiles = values["profiles"]
            if not isinstance(raw_profiles, list) or any(
                not isinstance(item, dict) or set(item) != {"name", "id", "connection", "protected"}
                for item in raw_profiles
            ):
                raise ValueError("Неверный список профилей.")
            values["profiles"] = [Profile(**item) for item in raw_profiles]
        result = cls(**values)
        result.validate()
        if result.profiles:
            active = next(p for p in result.profiles if p.id == result.active_profile)
            for key, value in active.connection.items():
                setattr(result, key, value)
        return result

    def save(self, path: Path) -> None:
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            "w", dir=path.parent, encoding="utf-8", delete_on_close=False
        ) as out:
            json.dump(asdict(self), out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
            out.close()
            os.replace(out.name, path)
