"""Real controllers over loopback. Run against the sibling FRN server when available."""

import asyncio
from contextlib import ExitStack, closing
from pathlib import Path
from time import monotonic

import pytest

from frnclient.controller import Controller
from frnclient.selftest import _Sound

SERVER = Path(__file__).resolve().parents[2] / "frn-server"
pytestmark = pytest.mark.skipif(
    not (SERVER / "frnserver/server.py").is_file(), reason="requires sibling frn-server checkout"
)


class Receiver:
    def __init__(self, path, port, name, stack, password="", reconnect=False):
        self.sounds = []
        self.pending = []

        def factory(push, error):
            audio = _Sound(push, error)
            audio.frame = bytes(range(256)) + bytes(69)
            self.sounds.append(audio)
            return audio

        self.control = stack.enter_context(closing(Controller(path, audio_factory=factory)))
        s = self.control.settings
        s.port = port
        s.email = f"{name}@example.org"
        s.callsign = name
        s.reconnect = reconnect
        self.control.connect(password)

    async def expect(self, kind, match=lambda x: True):
        start = monotonic()
        while monotonic() - start < 5:
            self.pending.extend(self.control.poll())
            for i, (k, data) in enumerate(self.pending):
                if k == kind and match(data):
                    self.pending.pop(i)
                    return data
            await asyncio.sleep(0.01)
        raise AssertionError((kind, self.pending))


def test_real_clients_across_rooms_and_echo(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVER))
    from frnserver.config import Config
    from frnserver.server import Server

    async def run():
        async with Server(Config(port=0)) as server:
            with ExitStack() as stack:
                a = Receiver(tmp_path / "a", server.port, "Альфа", stack)
                b = Receiver(tmp_path / "b", server.port, "Бета", stack)
                c = Receiver(tmp_path / "c", server.port, "Вега", stack)
                clients = await a.expect("clients", lambda value: len(value) == 3)
                assert await a.expect("nets") == ["Test", "Echo"]
                bid = (await b.expect("session"))["id"]
                assert {u["name"] for u in clients} == {"Альфа", "Бета", "Вега"}
                await c.expect("clients", lambda value: len(value) == 3)
                a.control.send_text("Проверка <1> & 2", bid)
                a.control.send_text("Общий канал")
                assert await b.expect("chat") == dict(
                    sender="Альфа", text="Проверка <1> & 2", private=True
                )
                assert (await c.expect("chat"))["text"] == "Общий канал"
                await b.expect("chat", lambda x: not x["private"])
                c.control.set_status(2)
                await a.expect("clients", lambda users: any(u["status"] == 2 for u in users))
                a.control.ptt(True)
                await a.expect("tx", bool)
                a.control.ptt(False)
                await b.expect("level", lambda p: p[0] > 0)
                assert b.sounds[0].received == [a.sounds[0].frame]
                assert not c.sounds[0].received
                a.control.switch_net("Echo")
                echo = await a.expect("session", lambda x: x["net"] == "Echo")
                await a.expect(
                    "clients", lambda users: len(users) == 1 and users[0]["id"] == echo["id"]
                )
                await b.expect(
                    "clients",
                    lambda users: len(users) == 2 and not any(u["name"] == "Альфа" for u in users),
                )
                a.control.ptt(True)
                await a.expect("tx", bool)
                a.control.ptt(False)
                await a.expect("level", lambda p: p[0] > 0)
                assert a.sounds[-1].received == [a.sounds[-1].frame]
                assert len(b.sounds[0].received) == 1

    asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)


def test_authenticated_moderation_and_wrong_password(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVER))
    from frnserver.config import Config, User, hash_password
    from frnserver.server import Server

    async def run():
        hash_value = hash_password("test-only")
        config = Config(
            port=0,
            users={
                "op@example.org": User(hash_value, admin=True),
                "pc@example.org": User(hash_value),
            },
        )
        async with Server(config) as server:
            with ExitStack() as stack:
                op = Receiver(tmp_path / "op", server.port, "OP", stack, "test-only")
                assert (await op.expect("session"))["role"] == "ADMIN"
                bad = Receiver(tmp_path / "bad", server.port, "pc", stack, "incorrect")
                assert "пароль" in await bad.expect("error")
                await bad.expect("state", lambda s: s == "disconnected")
                pc = Receiver(tmp_path / "pc", server.port, "pc", stack, "test-only")
                uid = (await pc.expect("session"))["id"]
                await op.expect("clients", lambda x: len(x) == 2)
                op.control.moderate("mute", uid)
                await pc.expect("clients", lambda x: any(u["muted"] for u in x))
                pc.control.ptt(True)
                assert "отключена" in await pc.expect("error")
                assert not pc.sounds[0].recording
                op.control.moderate("unmute", uid)
                await op.expect("clients", lambda x: any(u["muted"] for u in x))
                await op.expect("clients", lambda x: all(not u["muted"] for u in x))
                op.control.moderate("block", uid)
                await pc.expect("state", lambda s: s == "disconnected")
                blocked = Receiver(tmp_path / "blocked", server.port, "pc", stack, "test-only")
                assert "заблокирован" in await blocked.expect("error")
                op.control.moderate("unblock", uid)

    asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)


def test_reconnect_after_server_restart_and_keep_listen_mode(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVER))
    from frnserver.config import Config
    from frnserver.server import Server

    async def run():
        with ExitStack() as stack:
            async with Server(Config(port=0)) as server:
                port = server.port
                pc = Receiver(tmp_path / "pc", port, "RX", stack, reconnect=True)
                await pc.expect("session")
                await pc.expect("clients")
                pc.control.set_status(1)
                await pc.expect("clients", lambda users: users[0]["status"] == 1)
            await pc.expect("state", lambda value: value == "retrying")
            async with Server(Config(port=port)):
                await pc.expect("session")
                await pc.expect("clients", lambda users: users[0]["status"] == 1)
                pc.control.ptt(True)
                assert "отключена" in await pc.expect("error", lambda value: "отключена" in value)
                pc.control.disconnect()
                await pc.expect("state", lambda value: value == "disconnected")

    asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)


def test_vox_gateway_two_way_and_disconnect(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVER))
    from frnserver.config import Config
    from frnserver.server import Server

    async def run():
        with ExitStack() as stack:
            async with Server(Config(port=0)) as server:
                pc = Receiver(tmp_path / "PC", server.port, "PC", stack)
                await pc.expect("session")
                await pc.expect("clients")
                sounds = []

                def audio(push, error):
                    sound = _Sound(push, error)
                    sound.frame = b"R" * 325
                    sounds.append(sound)
                    return sound

                gateway = stack.enter_context(
                    closing(Controller(tmp_path / "GW", audio_factory=audio))
                )
                monkeypatch.setattr(gateway, "devices", lambda: (["RX"], ["TX"]))
                cfg = gateway.settings
                cfg.port = server.port
                cfg.callsign = "GW"
                cfg.gateway = cfg.vox = True
                cfg.band = "446.03125FM CTC131.8"
                cfg.input_device = "RX"
                cfg.output_device = "TX"
                gateway.connect()
                users = await pc.expect("clients", lambda users: len(users) == 2)
                assert users[1]["type"] == "1" and users[1]["band"] == cfg.band
                async with asyncio.timeout(3):
                    while not sounds or not sounds[0].recording:
                        await asyncio.sleep(0.01)
                sounds[0].push(sounds[0].frame, 0.7)
                await pc.expect("level", lambda p: p[0] > 0)
                assert pc.sounds[0].received == [sounds[0].frame]
                await asyncio.sleep(0.65)
                sounds[0].push(bytes(325), 0)
                await pc.expect("speaker", lambda x: not x)
                await asyncio.sleep(0.55)
                pc.control.ptt(True)
                await pc.expect("tx", bool)
                pc.control.ptt(False)
                async with asyncio.timeout(3):
                    while not sounds[0].received:
                        await asyncio.sleep(0.01)
                assert sounds[0].received == [pc.sounds[0].frame]
                assert not sounds[0].recording
            async with asyncio.timeout(3):
                states = []
                while "disconnected" not in states:
                    states.extend(value for key, value in gateway.poll() if key == "state")
                    await asyncio.sleep(0.01)
                assert "retrying" not in states

    asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)
