"""FRN wire examples, broken packets and an offline System Manager."""

import asyncio
import json
from contextlib import closing
from dataclasses import replace

import pytest

from frnclient import protocol as wire
from frnclient.controller import Controller
from frnclient.settings import Settings


def test_stream_boundaries():
    async def run():
        reader = asyncio.StreamReader()
        frame = bytes(range(256)) + bytes(69)
        raw = (
            b"\x00\x01\x01\x02\x02\x00\x02"
            + frame
            + b"\x03\x00\x0101\r\n<ID>2</ID><ON>RX</ON><M>1</M><S>1</S>\r\n"
            + b"\x043\r\n2\r\n"
            + "Привет".encode("cp1251")
            + b"\r\nP\r\n"
            + b"".join(bytes([kind]) + b"0\r\n" for kind in range(5, 11))
        )

        async def feed():
            for i in range(0, len(raw), 7):
                reader.feed_data(raw[i : i + 7])
                await asyncio.sleep(0)
            reader.feed_eof()

        task = asyncio.create_task(feed())
        packets = [await wire.read_packet(reader, "cp1251") for _ in range(11)]
        await task
        assert [p.kind for p in packets] == list(range(11))
        assert packets[1].index == 258
        assert packets[2] == wire.Packet(2, 2, frame)
        assert packets[3].index == 1
        user = wire.station(packets[3].rows[0])
        assert (user["name"], user["muted"], user["status"]) == ("RX", True, 1)
        assert packets[4].rows == ("2", "Привет", "P")
        assert reader.at_eof()

    asyncio.run(run())


@pytest.mark.parametrize(
    "data", [b"\xff", b"\x05-1\n", b"\x054097\n", b"\x041\n" + b"A" * 16384 + b"\n"]
)
def test_invalid_packet(data):
    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(data)
        reader.feed_eof()
        with pytest.raises(wire.ProtocolError):
            await wire.read_packet(reader, "utf-8")

    asyncio.run(run())


def test_welcome_only_reads_permissions_outside_greeting():
    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(b"2014000\r\n<MT><AL>OWNER</AL></MT><AL>WRONG</AL>\r\n")
        with pytest.raises(wire.LoginError):
            await wire.welcome(reader, Settings())
        reader.feed_data(b"2014000\r\n<MT><b>OK</b></MT><AL>OK</AL><NT>Test</NT><ID>123</ID>\r\n")
        info = await wire.welcome(reader, Settings())
        assert (info["motd"], info["id"], info["role"]) == ("OK", "123", "OK")

    asyncio.run(run())


def test_system_manager_directory_and_authentication(monkeypatch):
    async def run():
        requests = []
        replies = iter(
            [
                b"2\r\nbad\r\n1\r\nBad\r\n1\r\nNobody\r\n"
                b"localhost - Port: 10024\r\n2\r\nTest\r\n1\r\nRX\r\nEcho\r\n0\r\n",
                b"temporary\r\n",
                b"-\r\n",
                b"OK\r\n",
                b"NU\r\n",
            ]
        )

        async def respond(reader, writer):
            requests.append(await reader.readline())
            writer.write(next(replies))
            await writer.drain()
            await asyncio.wait_for(reader.read(), 2)
            writer.close()
            await writer.wait_closed()

        async with await asyncio.start_server(respond, "127.0.0.1", 0) as server:
            monkeypatch.setattr(wire, "SYSMAN", server.sockets[0].getsockname())
            assert await wire.directory("utf-8") == [
                dict(host="localhost", port=10024, net="Test", count=1),
                dict(host="localhost", port=10024, net="Echo", count=0),
            ]
            config = Settings(callsign="RX", email="rx@example.org", dynamic=True)
            token = await wire.dynamic_password(config, "account-password")
            auth = wire.login(config, token)
            assert b"account-password" not in auth and b"<PW>temporary</PW>" in auth
            with pytest.raises(wire.LoginError):
                await wire.dynamic_password(config, "account-password")
            assert (
                requests
                == [b"SM\r\n"] + [b"DP:<EA>rx@example.org</EA><PW>account-password</PW>\r\n"] * 2
            )

            request = wire.account_packet(config)
            assert request == (
                b"IG:<ON>RX</ON><EA>rx@example.org</EA><BC>PC Only</BC>"
                b"<DS></DS><NN></NN><CT></CT>\r\n"
            )
            await wire.request_account(request)
            with pytest.raises(wire.LoginError, match="уже"):
                await wire.request_account(request)
            assert requests[-2:] == [request, request]
            with pytest.raises(ValueError):
                wire.account_packet(replace(config, dynamic=False))
            with pytest.raises(ValueError):
                wire.account_packet(replace(config, email=""))

    asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)


def test_settings_and_injections(tmp_path):
    p = tmp_path / "folder" / "settings.json"
    assert Settings.load(p) == Settings()
    cfg = Settings(callsign="Один", favorites=[dict(host="localhost", port=10024, net="Test")])
    cfg.save(p)
    p.write_text(
        json.dumps({**json.loads(p.read_text("utf8")), "password": "do-not-store"}),
        encoding="utf-8",
    )
    stored = Settings.load(p)
    stored.save(p)
    assert stored == cfg and "do-not-store" not in p.read_text("utf8")
    for option in (
        dict(callsign="X\r\nP"),
        dict(net="</NT>"),
        dict(gateway="false"),
        dict(host="a:1234"),
        dict(port=True),
    ):
        with pytest.raises(ValueError):
            replace(cfg, **option).save(p)
    assert Settings.load(p) == cfg
    with pytest.raises(ValueError):
        wire.login(cfg, "foo</PW>")
    with pytest.raises(ValueError):
        wire.text_packet("x\r\nTX0", "", "utf-8")
    with pytest.raises(ValueError):
        wire.text_packet("Привет", "", "latin-1")


def test_gateway_explicit_route(tmp_path, monkeypatch):
    cfg = Settings(
        callsign="Test",
        gateway=True,
        band="446.03125FM",
        vox=True,
        input_device="RX",
        output_device="TX",
    )
    for option in (dict(band=""), dict(vox=False), dict(input_device=""), dict(output_device="")):
        with pytest.raises(ValueError):
            wire.login(replace(cfg, **option), "")
    assert b"<CL>1</CL><BC>446.03125FM</BC>" in wire.login(cfg, "")
    assert b"<CL>2</CL><BC>PC Only</BC>" in wire.login(replace(cfg, gateway=False), "")
    with closing(Controller(tmp_path / "client.json", audio_factory=object)) as control:
        control.settings = cfg
        monkeypatch.setattr(control, "devices", lambda: (["RX"], ["other"]))
        with pytest.raises(ValueError, match="недоступно"):
            control.connect()


def test_classic_greeting_without_id_and_muted_station():
    from frnclient.radio import Radio
    from frnclient.selftest import _Sound
    from frnclient.session import Session

    events = []
    cfg = Settings(callsign="RX")
    link = Session(cfg, "", lambda *e: events.append(e), _Sound)
    link.radio = Radio(cfg, _Sound, lambda b: None, link.event)
    own = "<ON>rx</ON><ID>123</ID><M>1</M>"
    link._handle(wire.Packet(3, rows=(own, "<ON>RX</ON><ID>77</ID>")))
    assert not link.identity
    link._handle(wire.Packet(3, rows=(own,)))
    assert ("identity", "123") in events and link.radio.muted
    with pytest.raises(ValueError):
        link.send_text("Hello", "")
    link.radio.close()


@pytest.mark.parametrize("recipient", ["0", "-1", " ", " 0 "])
def test_private_text_cannot_target_broadcast_ids(recipient):
    with pytest.raises(ValueError):
        wire.text_packet("private", recipient, "utf-8")
