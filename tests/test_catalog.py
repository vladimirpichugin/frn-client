"""Offline System Manager examples. All DNS and connection timings are simulated."""

import asyncio
import socket
from contextlib import asynccontextmanager, closing
from threading import Event
from time import monotonic, sleep
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from frnclient import catalog
from frnclient import protocol as wire
from frnclient.controller import Controller


def row(host="radio.example", net="Test", port=10024, **extra):
    return dict(host=host, port=port, net=net, count=0, **extra)


@pytest.mark.parametrize(
    "label", ["ru", "RUS", "Российская Федерация", "РФ", "Россия", "Russia", " Russian Federation "]
)
def test_explicit_country_overrides_domain(label):
    assert catalog.country_name(row("station.de", country=label)) == "Россия"


def test_domain_names_and_unreliable_metadata():
    for host in ("node.RU.", "эфир.рф", "node.su", "node.xn--p1ai"):
        assert catalog.country_name(row(host)) == "Россия"
    assert catalog.country_name(row("node.co.uk")) == "Великобритания"
    assert catalog.country_name(row("node.nl", country="unknown")) == "Нидерланды"
    assert catalog.country_name(row("node.org", country="Deutschland")) == "Германия"
    for host in ("node.ru.com", "127.0.0.1", "localhost", "::1", "russia.net", "ru"):
        assert catalog.country_name(row(host, "Russia", country="RX")) == catalog.UNKNOWN


def test_groups_prioritize_russia_then_fastest_hosts_and_leave_unknown_last():
    first = row("node.de", "A", latency_ms=3)
    second = row("Node.DE", "B", latency_ms=3)
    third = row("node.de", "A", port=10025, latency_ms=3)
    last = row("offline.de", latency_ms=None)
    rows = [
        row("node.it", latency_ms=3),
        last,
        row("node.net", latency_ms=1),
        row("node.ru"),
        third,
        second,
        first,
        row("node.pl", latency_ms=2),
        row("node.nl"),
    ]
    groups = catalog.grouped(rows)
    assert [name for name, _ in groups] == [
        "Россия",
        "Польша",
        "Германия",
        "Италия",
        "Нидерланды",
        catalog.UNKNOWN,
    ]
    assert groups[2][1] == [first, second, third, last]
    assert groups[2][1][0] is first
    assert catalog.endpoint_key(second) == ("node.de", 10024)


def test_directory_uses_only_recognized_station_countries_with_strict_majority(monkeypatch):
    fixture = (
        "4\nnode.example - Port: 10024\n2\nTest\n2\n"
        "<ON>Someone</ON><NN>RU</NN>\n<NN>Germany</NN>\n"
        "Echo\n2\n<NN>Россия</NN>\n<CT>Netherlands</CT>\n"
        "other.example - Port: 10024\n1\nNet\n4\n"
        "<NN>RU</NN>\n<NN>RU</NN>\n<NN>PL</NN>\n<NN>DE</NN>\n"
        "node.nl - Port: 10024\n1\nTest\n1\n<NN>RU</NN>\n"
        "localhost - Port: 10024\n1\nTest\n3\nRX\nRussia\n<NN>unrecognized</NN>\n"
    )

    @asynccontextmanager
    async def offline(*_):
        reader = asyncio.StreamReader()
        reader.feed_data(fixture.encode())
        reader.feed_eof()
        writer = Mock(drain=AsyncMock())
        yield reader, writer
        writer.write.assert_called_once_with(b"SM\r\n")

    monkeypatch.setattr(wire, "connection", offline)
    entries = asyncio.run(wire.directory("utf-8"))
    assert entries[:2] == [
        dict(row("node.example", net), count=2, country="Россия", country_source="participants")
        for net in ("Test", "Echo")
    ]
    assert entries[2] == dict(row("other.example", "Net"), count=4)
    assert catalog.country_name(entries[3]) == "Нидерланды"
    assert entries[4] == dict(row("localhost"), count=3)


def test_numeric_public_address_used_once_without_user_data(monkeypatch):
    async def run():
        loop = asyncio.get_running_loop()
        dns = AsyncMock(return_value=[(socket.AF_INET, 1, 6, "", ("8.8.8.8", 10024))])
        connect = AsyncMock()
        sock = MagicMock()
        with monkeypatch.context() as patch:
            patch.setattr(loop, "getaddrinfo", dns)
            patch.setattr(loop, "sock_connect", connect)
            patch.setattr(catalog.socket, "socket", Mock(return_value=sock))
            patch.setattr(catalog, "monotonic", Mock(side_effect=[10.0, 10.015]))
            assert await catalog._connection_time("test.example", 10024) == pytest.approx(15)
        dns.assert_awaited_once()
        channel = sock.__enter__.return_value
        connect.assert_awaited_once_with(channel, ("8.8.8.8", 10024))
        channel.send.assert_not_called()
        channel.sendall.assert_not_called()
        sock.__exit__.assert_called_once()

    asyncio.run(run())


def test_private_local_and_unavailable_targets_have_no_latency(monkeypatch):
    async def run():
        loop = asyncio.get_running_loop()
        dns = AsyncMock()
        connect = AsyncMock()
        monkeypatch.setattr(loop, "getaddrinfo", dns)
        monkeypatch.setattr(loop, "sock_connect", connect)
        assert await catalog._connection_time("localhost", 10024) is None
        dns.assert_not_awaited()
        for ip in (
            "127.0.0.1",
            "10.1.1.1",
            "192.168.0.9",
            "169.254.1.2",
            "::1",
            "fd00::1",
            "fec0::1",
            "::ffff:192.168.1.1",
            "224.1.2.3",
            "ff02::1",
            "100.64.0.1",
        ):
            dns.return_value = [(socket.AF_INET, 1, 6, "", (ip, 10024))]
            assert await catalog._connection_time("test.example", 10024) is None
        dns.side_effect = TimeoutError()
        assert await catalog._connection_time("test.example", 10024) is None
        connect.assert_not_awaited()

    asyncio.run(run())


def wait_for(control, kind):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        for event, data in control.poll():
            if event == kind:
                return data
        sleep(0.005)
    pytest.fail(f"Missing event {kind}")


def test_user_triggered_measurement_limited_to_current_directory_and_cached(tmp_path, monkeypatch):
    directory = AsyncMock(return_value=[row(), row("RADIO.example", "Echo")])
    monkeypatch.setattr(wire, "directory", directory)
    check = AsyncMock(return_value=4.5)
    monkeypatch.setattr(catalog, "_connection_time", check)
    with closing(Controller(tmp_path / "prefs", audio_factory=object)) as control:
        control.directory()
        rows = wait_for(control, "directory")
        check.assert_not_awaited()
        control.measure_directory([*rows, row("other.example"), row(port=10026)])
        key = ("radio.example", 10024)
        assert wait_for(control, "latency") == {key: 4.5}
        assert wait_for(control, "latency") == {}
        check.assert_awaited_once_with(*key)
        directory.return_value = [row()]
        control.directory()
        assert wait_for(control, "directory")[0]["latency_ms"] == 4.5
        control.measure_directory(rows)
        assert wait_for(control, "latency") == {key: 4.5}
        check.assert_awaited_once()
        directory.return_value = []
        control.directory()
        assert wait_for(control, "directory") == []
        control.measure_directory(rows)
        assert wait_for(control, "latency") == {}
        check.assert_awaited_once()


def test_refresh_error_keeps_successful_list_and_timing_failure_finishes(tmp_path, monkeypatch):
    directory = AsyncMock(side_effect=[[row()], TimeoutError()])
    monkeypatch.setattr(wire, "directory", directory)
    check = AsyncMock(side_effect=RuntimeError("untrusted detail"))
    monkeypatch.setattr(catalog, "_connection_time", check)
    with closing(Controller(tmp_path / "prefs", audio_factory=object)) as control:
        control.directory()
        rows = wait_for(control, "directory")
        control.directory()
        assert wait_for(control, "error").startswith("Каталог FRN.")
        control.measure_directory(rows)
        error = wait_for(control, "error")
        assert error.startswith("Каталог FRN.") and "untrusted detail" not in error
        assert wait_for(control, "latency") == {}
        check.assert_awaited_once()


def test_worker_count_is_bounded_and_cache_expires(monkeypatch):
    active = maximum = calls = 0

    async def simulated(host, port):
        nonlocal active, maximum, calls
        calls += 1
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0)
        active -= 1
        return 2.5

    async def run():
        clock = Mock(return_value=100.0)
        monkeypatch.setattr(catalog, "monotonic", clock)
        monkeypatch.setattr(catalog, "_connection_time", simulated)
        timings = catalog.DirectoryTimings()
        timings.load([row(f"node{i}.example") for i in range(24)])
        keys = tuple(timings.endpoints)
        updates = []
        await timings.measure(keys, updates.append)
        assert maximum == 6 and calls == len(keys)
        clock.return_value += 29
        await timings.measure(keys, updates.append)
        assert calls == len(keys)
        clock.return_value += 2
        await timings.measure(keys, updates.append)
        assert calls == 2 * len(keys) and len(updates) == 3 * len(keys)

    asyncio.run(run())


def test_partial_results_then_cancel_rejects_late_updates(tmp_path, monkeypatch):
    started = Event()
    cancelled = Event()

    async def simulated(host, port):
        if host == "slow.example":
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return None

    monkeypatch.setattr(wire, "directory", AsyncMock(return_value=[row(), row("slow.example")]))
    monkeypatch.setattr(catalog, "_connection_time", simulated)
    with closing(Controller(tmp_path / "prefs", audio_factory=object)) as control:
        control.directory()
        rows = wait_for(control, "directory")
        control.measure_directory(rows)
        assert started.wait(2)
        assert list(control.poll()) == [("latency", {("radio.example", 10024): None})]
        control.cancel_measure()
        assert cancelled.wait(2)
        control.measure_directory(rows[:1])
        assert wait_for(control, "latency") == {("radio.example", 10024): None}
        assert wait_for(control, "latency") == {}
