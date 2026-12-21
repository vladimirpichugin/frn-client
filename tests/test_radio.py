"""Drive half-duplex transitions using a simulated microphone and clock."""

import pytest

from frnclient import radio
from frnclient.selftest import _Sound
from frnclient.settings import Settings


@pytest.fixture
def rig(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(radio, "monotonic", lambda: now[0])
    sent = []
    events = []
    link = radio.Radio(Settings(), _Sound, sent.append, lambda *event: events.append(event))
    link.audio.frame = b"A" * 325
    yield link, now, sent, events
    link.close()


def test_release_before_grant_preserves_last_packet(rig):
    link, _, sent, _ = rig
    link.ptt(True)
    link.ptt(False)
    assert sent == [radio.TX_REQUEST]
    assert not link.audio.recording
    link.grant()
    assert sent == [radio.TX_REQUEST, radio.VOICE + link.audio.frame, radio.RX]
    assert not link.busy


def test_denial_and_late_grant_drop_buffer(rig):
    link, now, sent, events = rig
    link.ptt(True)
    link.audio.push(link.audio.frame, 0.5)
    link.tick()
    now[0] += 3.1
    link.tick()
    link.grant()
    assert not link.busy and not link.audio.recording
    assert sent == [radio.TX_REQUEST, radio.RX, radio.RX]
    assert any(k == "error" for k, _ in events)


def test_vox_preroll_silence_and_gateway_pause(rig):
    link, now, sent, _ = rig
    link.configure(
        Settings(
            vox=True, gateway=True, threshold=35, input_device="RX", output_device="TX", band="PMR"
        )
    )
    now[0] += 1
    link.tick()
    quiet = b"Q" * 325
    link.audio.push(quiet, 0.1)
    link.tick()
    assert not sent
    link.audio.push(link.audio.frame, 0.4)
    link.tick()
    link.grant()
    assert sent == [radio.TX_REQUEST, radio.VOICE + quiet, radio.VOICE + link.audio.frame]
    now[0] += 0.7
    link.audio.push(quiet, 0.05)
    link.tick()
    assert sent[-1] == radio.RX and not link.audio.recording
    link.receive(quiet)
    now[0] += 1.4
    link.tick()
    assert not link.audio.recording
    now[0] += 0.2
    link.tick()
    assert link.audio.recording and not link.busy
    link.muted = True
    link.tick()
    assert not link.audio.recording


def test_foreign_audio_aborts_pending_ptt(rig):
    link, now, sent, _ = rig
    link.ptt(True)
    link.receive(b"B" * 325)
    link.ptt(True)
    assert sent == [radio.TX_REQUEST, radio.RX]
    assert link.audio.received == [b"B" * 325] and not link.audio.recording
    now[0] += 1
    link.ptt(True)
    link.grant()
    now[0] += 181
    link.tick()
    assert sent[-1] == radio.RX and not link.busy
