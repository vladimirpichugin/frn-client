"""Synthetic WinMM buffers only. No test opens an audio endpoint."""

import ctypes as ct
from array import array
from contextlib import nullcontext
from threading import Event, current_thread, main_thread

import pytest

from frnclient import audio
from frnclient.codec import GSM_BYTES, PCM_BYTES, PCM_FORMAT

PCM = array("h", [16384, -16384] * (PCM_BYTES // 4)).tobytes()
FRAME = bytes(GSM_BYTES)


class Driver:
    def __init__(self):
        self.opened = []
        self.pending = []
        self.played = []
        self.closed = []
        self.encoded = []
        self.received = []
        self.errors = []
        self.event = Event()
        self.resets = 0
        self.fail_start = False
        self.fail_write = False

    def capture(self, frame, level):
        assert current_thread() is not main_thread()
        self.received.append((frame, level))
        self.event.set()

    def waveInOpen(self, handle, index, fmt, *args):
        assert fmt == PCM_FORMAT
        handle._obj.value = 11
        self.opened.append(("in", index))
        return 0

    def waveOutOpen(self, handle, index, fmt, *args):
        assert fmt == PCM_FORMAT
        handle._obj.value = 12
        self.opened.append(("out", index))
        return 0

    def waveInPrepareHeader(self, handle, ptr, size):
        assert size == ct.sizeof(audio._Header)
        assert ptr._obj.length == PCM_BYTES
        return 0

    waveOutPrepareHeader = waveInPrepareHeader

    def waveInAddBuffer(self, handle, ptr, size):
        header = ptr._obj
        header.flags = audio._INQUEUE
        assert header.recorded == 0
        self.pending.append(header)
        return 0

    def waveInStart(self, handle):
        if self.fail_start:
            return 1
        self.fill(PCM)
        return 0

    def fill(self, data):
        header = self.pending.pop(0)
        header.data.contents.raw = data
        header.recorded = len(data)
        header.flags = audio._DONE

    def waveInStop(self, handle):
        self.fill(PCM[:160])
        return 0

    def waveInReset(self, handle):
        for header in self.pending:
            header.flags = audio._DONE
        self.pending.clear()
        return 0

    def waveOutWrite(self, handle, ptr, size):
        if self.fail_write:
            return 1
        header = ptr._obj
        assert not header.flags & audio._INQUEUE
        self.played.append(header.data.contents.raw)
        header.flags = audio._INQUEUE
        self.pending.append(header)
        return 0

    def waveOutReset(self, handle):
        self.resets += 1
        return self.waveInReset(handle)

    def waveInUnprepareHeader(self, handle, ptr, size):
        assert not ptr._obj.flags & audio._INQUEUE
        return 0

    waveOutUnprepareHeader = waveInUnprepareHeader

    def waveInClose(self, handle):
        self.closed.append(handle.value)
        return 0

    waveOutClose = waveInClose

    def waveInGetErrorTextW(self, code, text, size):
        text.value = "Сбой"
        return 0

    waveOutGetErrorTextW = waveInGetErrorTextW


@pytest.fixture
def driver(monkeypatch):
    driver = Driver()

    class Encoder:
        def encode(self, pcm):
            driver.encoded.append(pcm)
            return FRAME

        def close(self):
            pass

    class Decoder:
        def decode(self, frame):
            assert frame == FRAME
            return PCM

        def close(self):
            pass

    monkeypatch.setattr(audio, "_mm", driver)
    monkeypatch.setattr(audio, "Encoder", Encoder)
    monkeypatch.setattr(audio, "Decoder", Decoder)
    return driver


@pytest.fixture
def streams(driver, monkeypatch):
    monkeypatch.setattr(
        audio, "_names", lambda capture: {"Микрофон": 2} if capture else {"Conexant": 3}
    )
    streams = audio.Audio(driver.capture, driver.errors.append)
    yield streams
    streams.close()


def test_enumerate_full_names_and_disambiguate_duplicates(driver, monkeypatch):
    def caps(index, ptr, size):
        ptr._obj.name = "Динамики (Conexant SmartAudio H" if index == 0 else "USB Audio"
        return 0

    def message(index, kind, buf, size):
        buf.value = f"endpoint{index}"
        return 0

    def friendly(enum, endpoint):
        return "Динамики (Conexant SmartAudio HD)" if endpoint == "endpoint0" else ""

    driver.waveInGetNumDevs = lambda: 0
    driver.waveOutGetNumDevs = lambda: 3
    driver.waveInMessage = driver.waveOutMessage = message
    driver.waveInGetDevCapsW = driver.waveOutGetDevCapsW = caps
    monkeypatch.setattr(audio, "_enumerator", nullcontext)
    monkeypatch.setattr(audio, "_friendly_name", friendly)
    inputs, outputs = audio.devices()
    assert inputs == []
    assert outputs[0] == "Динамики (Conexant SmartAudio HD)"
    assert len(set(outputs)) == 3 and all("USB Audio" in item for item in outputs[1:])
    assert not driver.opened


def test_press_release_drains_partial_frame_and_closes_microphone(streams, driver):
    streams.input_volume = 50
    streams.output_volume = 0
    streams.start_input("Микрофон")
    assert driver.event.wait(1)
    streams.stop_input()
    assert not driver.errors
    assert driver.opened == [("in", 2)] and driver.closed == [11]
    assert driver.received == [(FRAME, 0.25), (FRAME, 0.25)]
    half = array("h", [8192, -8192] * (PCM_BYTES // 4)).tobytes()
    assert driver.encoded == [half, half[:160] + bytes(PCM_BYTES - 160)]


def test_output_volume_mute_device_change_and_bounded_queue(streams, driver):
    streams.input_volume = 0
    streams.output_volume = 50
    for _ in range(5):
        assert streams.play(FRAME, "Conexant") == 0.25
    assert driver.opened == [("out", 3)]
    assert array("h", driver.played[0])[0] == 8192
    assert driver.resets == 1
    assert streams.play(FRAME, "") == 0.25
    assert driver.opened[-1] == ("out", audio._MAPPER)
    assert driver.closed == [12]
    streams.output_volume = 0
    assert streams.play(FRAME, "") == 0.0
    assert not driver.pending
    assert driver.closed == [12, 12]


def test_ptt_stops_playback_and_does_not_play_echo(streams, driver):
    streams.play(FRAME, "Conexant")
    streams.start_input("")
    assert driver.closed == [12]
    assert driver.opened[-1] == ("in", audio._MAPPER)
    assert streams.play(FRAME, "Conexant") == 0.0
    assert len(driver.played) == 1
    streams.close()
    assert driver.closed == [12, 11]


def test_never_substitute_a_missing_device_or_play_a_short_packet(streams, driver):
    with pytest.raises(OSError, match="недоступно"):
        streams.start_input("USB")
    with pytest.raises(OSError, match="недоступно"):
        streams.play(FRAME, "USB")
    with pytest.raises(ValueError):
        streams.play(FRAME[:-1], "")
    assert not driver.opened


def test_open_and_write_errors_release_handles(streams, driver):
    driver.fail_start = True
    with pytest.raises(OSError, match="Микрофон"):
        streams.start_input("")
    driver.fail_write = True
    with pytest.raises(OSError, match="Динамики"):
        streams.play(FRAME, "Conexant")
    assert driver.closed == [11, 12]
    assert not driver.pending


def test_capture_failure_reports_error_and_releases_input(streams, driver):
    driver.waveInStart = lambda handle: driver.fill(b"") or 0
    streams.start_input("")
    streams.stop_input()
    assert driver.errors and "Микрофон" in driver.errors[0]
    assert driver.closed == [11]


def test_16_bit_peak_and_gain_limits():
    extremes = array("h", [-32768, 32767]).tobytes()
    assert audio._volume(extremes, 101) == (extremes, 1)
    assert audio._volume(extremes, 0) == (bytes(4), 0)
