from array import array
from contextlib import closing
from math import sin, tau
from unittest.mock import Mock

import pytest

from frnclient.codec import Decoder, Encoder


@pytest.mark.parametrize(
    ("results", "flags"),
    [([512, 8], [0, 4]), ([8], [0])],
)
def test_buffered_conversion_retries_only_unsupported_streams(monkeypatch, results, flags):
    api = Mock()
    api.acmStreamOpen.side_effect = results
    monkeypatch.setattr("frnclient.codec.ct.WinDLL", Mock(return_value=api))
    with pytest.raises(OSError, match="ACM 8"):
        Encoder()
    assert [call.args[-1] for call in api.acmStreamOpen.call_args_list] == flags
    api.acmStreamPrepareHeader.assert_not_called()


def test_wav49_audio_packets_round_trip_with_two_separate_streams():
    # 200 ms at 8 kHz, no sound device involved. GSM is lossy and has filter delay.
    with closing(Encoder()) as encoder, closing(Decoder()) as decoder:
        for frequency in [400, 800, 600]:
            tone = array("h", (int(8000 * sin(tau * frequency * i / 8000)) for i in range(1600)))
            packet = encoder.encode(tone.tobytes())
            assert len(packet) == 325
            pcm = decoder.decode(packet)
            assert len(pcm) == 3200
            samples = array("h", pcm)[320:]
            assert 5000 < max(samples) < 16000
            crossings = sum(a < 0 <= b for a, b in zip(samples[:-1], samples[1:], strict=True))
            assert abs(crossings / 0.16 - frequency) < 20


def test_unexpected_packet_sizes_and_closed_streams():
    with closing(Encoder()) as encoder, closing(Decoder()) as decoder:
        for n in (0, 3199, 3201):
            with pytest.raises(ValueError):
                encoder.encode(bytes(n))
        for n in (0, 324, 326):
            with pytest.raises(ValueError):
                decoder.decode(bytes(n))
        assert len(decoder.decode(encoder.encode(bytes(3200)))) == 3200
    encoder.close()
    decoder.close()
    with pytest.raises(OSError, match="закрыт"):
        encoder.encode(bytes(3200))
    with pytest.raises(OSError, match="закрыт"):
        decoder.decode(bytes(325))
