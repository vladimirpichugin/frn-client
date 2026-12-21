"""Country hints and on-demand connection times for the FRN directory."""

import asyncio
import socket
from collections import defaultdict
from ipaddress import ip_address
from math import inf
from time import monotonic

UNKNOWN = "Страна не определена"

# Only recognize complete country labels. Callsigns, network names and free-form
# descriptions can refer to any country, regardless of where a server is hosted.
_COUNTRIES = {
    "ru": ("Россия", "Russia", "RUS", "РФ", "Российская Федерация", "Russian Federation"),
    "al": ("Албания", "Albania"),
    "am": ("Армения", "Armenia"),
    "ar": ("Аргентина", "Argentina"),
    "at": ("Австрия", "Austria", "Österreich"),
    "au": ("Австралия", "Australia"),
    "az": ("Азербайджан", "Azerbaijan"),
    "ba": ("Босния и Герцеговина", "Bosnia and Herzegovina"),
    "be": ("Бельгия", "Belgium", "België", "Belgique"),
    "bg": ("Болгария", "Bulgaria", "България"),
    "br": ("Бразилия", "Brazil", "Brasil"),
    "by": ("Беларусь", "Belarus", "Белоруссия", "BLR"),
    "ca": ("Канада", "Canada"),
    "ch": ("Швейцария", "Switzerland", "Schweiz", "Suisse"),
    "cl": ("Чили", "Chile"),
    "cn": ("Китай", "China"),
    "co": ("Колумбия", "Colombia"),
    "cu": ("Куба", "Cuba"),
    "cy": ("Кипр", "Cyprus"),
    "cz": ("Чехия", "Czech Republic", "Czechia", "Česko"),
    "de": ("Германия", "Germany", "Deutschland", "DEU"),
    "dk": ("Дания", "Denmark", "Danmark"),
    "ee": ("Эстония", "Estonia", "Eesti"),
    "eg": ("Египет", "Egypt"),
    "es": ("Испания", "Spain", "España"),
    "fi": ("Финляндия", "Finland", "Suomi"),
    "fr": ("Франция", "France", "FRA"),
    "gb": ("Великобритания", "United Kingdom", "Great Britain", "UK", "GBR"),
    "ge": ("Грузия", "Georgia"),
    "gr": ("Греция", "Greece", "Ελλάδα"),
    "hr": ("Хорватия", "Croatia", "Hrvatska"),
    "hu": ("Венгрия", "Hungary", "Magyarország"),
    "id": ("Индонезия", "Indonesia"),
    "ie": ("Ирландия", "Ireland"),
    "il": ("Израиль", "Israel"),
    "in": ("Индия", "India"),
    "ir": ("Иран", "Iran"),
    "is": ("Исландия", "Iceland", "Ísland"),
    "it": ("Италия", "Italy", "Italia", "ITA"),
    "jp": ("Япония", "Japan"),
    "kg": ("Кыргызстан", "Kyrgyzstan", "Киргизия"),
    "kr": ("Южная Корея", "South Korea"),
    "kz": ("Казахстан", "Kazakhstan", "Қазақстан", "KAZ"),
    "lt": ("Литва", "Lithuania", "Lietuva"),
    "lu": ("Люксембург", "Luxembourg"),
    "lv": ("Латвия", "Latvia", "Latvija"),
    "ma": ("Марокко", "Morocco"),
    "md": ("Молдова", "Moldova", "Молдавия"),
    "mk": ("Северная Македония", "North Macedonia"),
    "mn": ("Монголия", "Mongolia"),
    "mx": ("Мексика", "Mexico", "México"),
    "my": ("Малайзия", "Malaysia"),
    "nl": ("Нидерланды", "Netherlands", "The Netherlands", "Nederland", "Holland", "NLD"),
    "no": ("Норвегия", "Norway", "Norge"),
    "nz": ("Новая Зеландия", "New Zealand"),
    "pe": ("Перу", "Peru"),
    "ph": ("Филиппины", "Philippines"),
    "pl": ("Польша", "Poland", "Polska", "POL"),
    "pt": ("Португалия", "Portugal"),
    "ro": ("Румыния", "Romania", "România"),
    "rs": ("Сербия", "Serbia", "Srbija", "Србија"),
    "se": ("Швеция", "Sweden", "Sverige"),
    "si": ("Словения", "Slovenia", "Slovenija"),
    "sk": ("Словакия", "Slovakia", "Slovensko"),
    "th": ("Таиланд", "Thailand"),
    "tj": ("Таджикистан", "Tajikistan"),
    "tr": ("Турция", "Turkey", "Türkiye"),
    "ua": ("Украина", "Ukraine", "Україна", "UKR"),
    "us": ("США", "United States", "United States of America", "USA"),
    "uz": ("Узбекистан", "Uzbekistan"),
    "ve": ("Венесуэла", "Venezuela"),
    "vn": ("Вьетнам", "Vietnam"),
    "za": ("ЮАР", "South Africa"),
}
_ALIASES = {
    alias.casefold(): names[0] for code, names in _COUNTRIES.items() for alias in (code, *names)
}
_SUFFIXES = {code: names[0] for code, names in _COUNTRIES.items()}
_SUFFIXES.update({"рф": "Россия", "xn--p1ai": "Россия", "su": "Россия", "uk": "Великобритания"})


def country_label(value):
    return _ALIASES.get(" ".join(value.casefold().split())) if isinstance(value, str) else None


def country_name(row):
    if country := country_label(row.get("country")):
        return country
    name, _, suffix = row["host"].rstrip(".").casefold().rpartition(".")
    return _SUFFIXES.get(suffix, UNKNOWN) if name else UNKNOWN


def endpoint_key(row):
    return row["host"].casefold(), int(row["port"])


def grouped(rows):
    """Keep the original rows so the dialog can select the right network after sorting."""
    groups = defaultdict(list)
    for row in rows:
        groups[country_name(row)].append(row)

    def by_server(row):
        delay = row.get("latency_ms")
        return delay if delay is not None else inf, endpoint_key(row), row["net"].casefold()

    for group in groups.values():
        group.sort(key=by_server)

    def by_country(item):
        name, group = item
        return name != "Россия", name == UNKNOWN, by_server(group[0])[0], name.casefold()

    return sorted(groups.items(), key=by_country)


async def _connection_time(host, port):
    """Time one TCP handshake without sending any FRN login or payload."""
    if host.rstrip(".").rpartition(".")[2] in {"localhost", "local", "lan", "internal"}:
        return None
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(2):
            records = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            for family, _, _, _, address in records:
                ip = ip_address(address[0])
                if (
                    not ip.is_global
                    or ip.is_multicast
                    or ip.is_reserved
                    or (ip.version == 6 and ip.is_site_local)
                ):
                    continue
                # Connect to the checked numeric address, without resolving the name again.
                with socket.socket(family, socket.SOCK_STREAM) as sock:
                    sock.setblocking(False)
                    start = monotonic()
                    await loop.sock_connect(sock, (str(ip), port))
                    return (monotonic() - start) * 1000
    except OSError, ValueError:
        pass
    return None


class DirectoryTimings:
    """Owned by the network loop. Only the last System Manager reply grants eligibility."""

    def __init__(self):
        self.endpoints = set()
        self.cache = {}

    def load(self, rows):
        self.endpoints = {endpoint_key(row) for row in rows}
        now = monotonic()
        self.cache = {
            key: saved
            for key, saved in self.cache.items()
            if key in self.endpoints and saved[0] > now
        }
        for row in rows:
            if saved := self.cache.get(endpoint_key(row)):
                row["latency_ms"] = saved[1]

    async def measure(self, keys, report):
        pending = (key for key in keys if key in self.endpoints)

        async def worker():
            for key in pending:
                saved = self.cache.get(key)
                if saved and saved[0] > monotonic():
                    delay = saved[1]
                else:
                    delay = await _connection_time(*key)
                    self.cache[key] = monotonic() + 30, delay
                report((key, delay))

        async with asyncio.TaskGroup() as group:
            for _ in range(min(6, len(keys))):
                group.create_task(worker())
