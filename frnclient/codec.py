"""FRN packets are five Microsoft GSM 6.10 (WAV49) blocks, without a WAV header."""

import ctypes as ct
import struct
from ctypes import wintypes as wt

RATE = 8000
SAMPLES = 5 * 320
PCM_BYTES = SAMPLES * 2
GSM_BYTES = 5 * 65
# WAVEFORMATEX and GSM610WAVEFORMAT from mmreg.h. One WAV49 block holds 40 ms.
PCM_FORMAT = struct.pack("<HHIIHHH", 1, 1, RATE, RATE * 2, 2, 16, 0)
_GSM_FORMAT = struct.pack("<HHIIHHHH", 0x31, 1, RATE, 1625, 65, 0, 2, 320)
_ACMERR_NOTPOSSIBLE = 512
_ACM_STREAMOPENF_NONREALTIME = 0x04
_START = 0x10
_BLOCKALIGN = 0x04


class _Header(ct.Structure):
    """ACMSTREAMHEADER. The Windows SDK uses byte packing even on x64."""

    _pack_ = 1
    _fields_ = [
        ("size", wt.DWORD),
        ("status", wt.DWORD),
        ("user", ct.c_size_t),
        ("src", ct.c_void_p),
        ("src_length", wt.DWORD),
        ("src_used", wt.DWORD),
        ("src_user", ct.c_size_t),
        ("dst", ct.c_void_p),
        ("dst_length", wt.DWORD),
        ("dst_used", wt.DWORD),
        ("dst_user", ct.c_size_t),
        ("reserved", wt.DWORD * (15 if ct.sizeof(ct.c_void_p) == 8 else 10)),
    ]


def _check(result: int) -> None:
    if result:
        raise OSError(
            f"Сбой GSM 6.10 (ACM {result}). Проверьте наличие кодека Microsoft GSM в Windows."
        )


class _Stream:
    def __init__(self, *, encode: bool):
        self._api = ct.WinDLL("msacm32.dll", winmode=0x800)
        src, dst = (PCM_FORMAT, _GSM_FORMAT) if encode else (_GSM_FORMAT, PCM_FORMAT)
        self._src = ct.create_string_buffer(PCM_BYTES if encode else GSM_BYTES)
        self._dst = ct.create_string_buffer(GSM_BYTES if encode else PCM_BYTES)
        self._header = _Header(
            size=ct.sizeof(_Header),
            src=ct.addressof(self._src),
            src_length=len(self._src),
            dst=ct.addressof(self._dst),
            dst_length=len(self._dst),
        )
        self._handle = wt.HANDLE()
        args = (ct.byref(self._handle), None, src, dst, None, 0, 0)
        result = self._api.acmStreamOpen(*args, 0)
        if result == _ACMERR_NOTPOSSIBLE:
            # Some GSM drivers only accept buffered conversion. WinMM handles our timing.
            result = self._api.acmStreamOpen(*args, _ACM_STREAMOPENF_NONREALTIME)
        _check(result)
        result = self._api.acmStreamPrepareHeader(self._handle, ct.byref(self._header), 0)
        if result:
            self._api.acmStreamClose(self._handle, 0)
            _check(result)
        self._flags = _START | _BLOCKALIGN

    def _convert(self, data: bytes) -> bytes:
        if not self._handle:
            raise OSError("Кодек GSM 6.10 закрыт.")
        if len(data) != len(self._src):
            raise ValueError(f"В звуковом пакете должно быть {len(self._src)} байт.")
        self._src.raw = data
        header = self._header
        _check(self._api.acmStreamConvert(self._handle, ct.byref(header), self._flags))
        self._flags = _BLOCKALIGN
        if header.src_used != header.src_length or header.dst_used != header.dst_length:
            raise OSError("Кодек GSM 6.10 вернул неполный пакет.")
        return self._dst.raw

    def close(self) -> None:
        if self._handle:
            handle, self._handle = self._handle, wt.HANDLE()
            try:
                _check(self._api.acmStreamUnprepareHeader(handle, ct.byref(self._header), 0))
            finally:
                _check(self._api.acmStreamClose(handle, 0))


class Encoder(_Stream):
    def __init__(self):
        super().__init__(encode=True)

    def encode(self, pcm: bytes) -> bytes:
        return self._convert(pcm)


class Decoder(_Stream):
    def __init__(self):
        super().__init__(encode=False)

    def decode(self, frame: bytes) -> bytes:
        return self._convert(frame)
