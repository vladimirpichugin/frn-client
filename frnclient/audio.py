"""WinMM shared-mode capture/playback for a single FRN connection."""

import ctypes as ct
from array import array
from collections import Counter, deque
from collections.abc import Callable
from contextlib import ExitStack, closing, contextmanager
from ctypes import wintypes as wt
from threading import Event, Thread
from time import monotonic
from uuid import UUID
from zlib import crc32

from .codec import GSM_BYTES, PCM_BYTES, PCM_FORMAT, Decoder, Encoder

_mm = ct.WinDLL("winmm.dll", winmode=0x800)
_ole = ct.WinDLL("ole32.dll", winmode=0x800)
_MAPPER = 0xFFFFFFFF
_DONE = 1
_INQUEUE = 0x10


class _Caps(ct.Structure):
    """WAVEOUTCAPSW. The shorter WAVEINCAPSW omits the last DWORD."""

    _fields_ = [
        ("manufacturer", wt.WORD),
        ("product", wt.WORD),
        ("version", wt.DWORD),
        ("name", wt.WCHAR * 32),
        ("formats", wt.DWORD),
        ("channels", wt.WORD),
        ("reserved", wt.WORD),
        ("support", wt.DWORD),
    ]


# waveIn/OutGetDevCapsW truncates names at 31 characters. Ask the same endpoint
# for its friendly name and adapter via Core Audio before falling back to WinMM.
_ENUMERATOR = UUID("bcde0395-e52f-467c-8e3d-c4579291692e").bytes_le
_IID = UUID("a95664d2-9614-4f35-a746-de8db63617e6").bytes_le
_DEVICE_NAME = UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le + (14).to_bytes(4, "little")
_ADAPTER = UUID("026e516e-b814-414b-83cd-856d6fef4822").bytes_le + (2).to_bytes(4, "little")
_release = ct.WINFUNCTYPE(wt.ULONG)(2, "Release")
_get_device = ct.WINFUNCTYPE(ct.HRESULT, wt.LPCWSTR, ct.c_void_p)(5, "GetDevice")
_open_store = ct.WINFUNCTYPE(ct.HRESULT, wt.DWORD, ct.c_void_p)(4, "OpenPropertyStore")
_get_value = ct.WINFUNCTYPE(ct.HRESULT, ct.c_char_p, ct.c_void_p)(5, "GetValue")


@contextmanager
def _enumerator():
    # The caller (e.g. Tk) may have already initialized COM in another apartment.
    initialized = _ole.CoInitializeEx(None, 0) >= 0
    enum = ct.c_void_p()
    try:
        if _ole.CoCreateInstance(_ENUMERATOR, None, 1, _IID, ct.byref(enum)) < 0:
            yield None
        else:
            yield enum
    finally:
        if enum:
            _release(enum)
        if initialized:
            _ole.CoUninitialize()


def _property(store, key: bytes) -> str:
    # PROPVARIANT has an 8-byte type header and a union of up to two pointers.
    value = ct.create_string_buffer(8 + 2 * ct.sizeof(ct.c_void_p))
    _get_value(store, key, value)
    try:
        if wt.WORD.from_buffer(value).value == 31:  # VT_LPWSTR
            return wt.LPWSTR.from_buffer(value, 8).value or ""
        return ""
    finally:
        _ole.PropVariantClear(value)


def _friendly_name(enum, endpoint: str) -> str:
    if not enum or not endpoint:
        return ""
    device, store = ct.c_void_p(), ct.c_void_p()
    try:
        _get_device(enum, endpoint, ct.byref(device))
        _open_store(device, 0, ct.byref(store))
        name = _property(store, _DEVICE_NAME)
        adapter = _property(store, _ADAPTER)
        if name and adapter and adapter.casefold() not in name.casefold():
            return f"{name} ({adapter})"
        return name or adapter
    except ct.COMError, OSError:
        return ""
    finally:
        if store:
            _release(store)
        if device:
            _release(device)


def _names(capture: bool) -> dict[str, int]:
    count = _mm.waveInGetNumDevs if capture else _mm.waveOutGetNumDevs
    caps = _mm.waveInGetDevCapsW if capture else _mm.waveOutGetDevCapsW
    message = _mm.waveInMessage if capture else _mm.waveOutMessage
    size = _Caps.support.offset if capture else ct.sizeof(_Caps)
    found = []
    with _enumerator() as enum:
        for index in range(count()):
            info = _Caps()
            if caps(index, ct.byref(info), size):
                continue
            buf = ct.create_unicode_buffer(512)
            # DRV_QUERYFUNCTIONINSTANCEID. The endpoint ID stays opaque.
            code = message(index, 0x0811, buf, ct.sizeof(buf))
            endpoint = "" if code else buf.value
            name = _friendly_name(enum, endpoint) or info.name or "Аудиоустройство"
            found.append((name, endpoint, index))
    counts = Counter(name for name, _, _ in found)
    names = {}
    for name, endpoint, index in found:
        if counts[name] > 1:
            tag = f"{crc32(endpoint.encode()):08x}" if endpoint else str(index + 1)
            name = f"{name} [{tag}]"
        names[name] = index
    return names


def devices() -> tuple[list[str], list[str]]:
    return list(_names(True)), list(_names(False))


def _check(code: int, capture: bool) -> None:
    if code:
        text = ct.create_unicode_buffer(256)
        describe = _mm.waveInGetErrorTextW if capture else _mm.waveOutGetErrorTextW
        describe(code, text, len(text))
        role = "Микрофон" if capture else "Динамики"
        raise OSError(f"{role}. {text.value or 'Ошибка Windows'} (WinMM {code}).")


class _Header(ct.Structure):
    """WAVEHDR. The driver owns the pointed-to storage until WHDR_DONE."""

    _fields_ = [
        ("data", ct.POINTER(ct.c_char * PCM_BYTES)),
        ("length", wt.DWORD),
        ("recorded", wt.DWORD),
        ("user", ct.c_size_t),
        ("flags", wt.DWORD),
        ("loops", wt.DWORD),
        ("next", ct.c_void_p),
        ("reserved", ct.c_size_t),
    ]


class _Wave:
    def __init__(self, name: str, *, capture: bool):
        index = _MAPPER
        if name:
            index = _names(capture).get(name)
            if index is None:
                raise OSError(f"Устройство «{name}» недоступно. Обновите список устройств.")
        self.name = name
        self._capture = capture
        self._handle = wt.HANDLE()
        self._buffers = deque()
        open_device = _mm.waveInOpen if capture else _mm.waveOutOpen
        prepare = _mm.waveInPrepareHeader if capture else _mm.waveOutPrepareHeader
        _check(open_device(ct.byref(self._handle), index, PCM_FORMAT, 0, 0, 0), capture)
        try:
            for _ in range(4):
                header = _Header(
                    data=ct.pointer(ct.create_string_buffer(PCM_BYTES)), length=PCM_BYTES
                )
                _check(prepare(self._handle, ct.byref(header), ct.sizeof(header)), capture)
                self._buffers.append(header)
                if capture:
                    self._queue(header)
            if capture:
                _check(_mm.waveInStart(self._handle), True)
        except BaseException:
            self.close()
            raise

    def _queue(self, header):
        header.recorded = 0
        _check(_mm.waveInAddBuffer(self._handle, ct.byref(header), ct.sizeof(header)), True)

    def read(self, stop: Event):
        last = monotonic()
        while not stop.is_set():
            header = self._buffers[0]
            if not header.flags & _DONE:
                if monotonic() - last > 2:
                    raise OSError("Микрофон не отвечает. Проверьте подключение.")
                stop.wait(0.01)
                continue
            if not header.recorded:
                raise OSError("Микрофон перестал передавать звук.")
            last = monotonic()
            data = header.data.contents.raw[: header.recorded]
            self._queue(header)
            self._buffers.rotate(-1)
            yield data

        # Stop returns the in-progress buffer. Reset also returns queued empty
        # buffers. Drain in recording order before releasing any storage.
        _check(_mm.waveInStop(self._handle), True)
        _check(_mm.waveInReset(self._handle), True)
        for header in self._buffers:
            if header.recorded:
                yield header.data.contents.raw[: header.recorded]

    def write(self, pcm: bytes) -> None:
        header = self._buffers[0]
        if header.flags & _INQUEUE:
            # Drop a stale backlog instead of accumulating delay after network stalls.
            _check(_mm.waveOutReset(self._handle), False)
        header.data.contents.raw = pcm
        _check(_mm.waveOutWrite(self._handle, ct.byref(header), ct.sizeof(header)), False)
        self._buffers.rotate(-1)

    def close(self) -> None:
        capture = self._capture
        reset = _mm.waveInReset if capture else _mm.waveOutReset
        unprepare = _mm.waveInUnprepareHeader if capture else _mm.waveOutUnprepareHeader
        close = _mm.waveInClose if capture else _mm.waveOutClose
        error = reset(self._handle)
        for header in self._buffers:
            result = unprepare(self._handle, ct.byref(header), ct.sizeof(header))
            error = error or result
        result = close(self._handle)
        _check(error or result, capture)


def _volume(pcm: bytes, percent: int) -> tuple[bytes, float]:
    """Apply local gain without changing any system or device volume setting."""
    if percent <= 0:
        return bytes(len(pcm)), 0.0
    samples = array("h", pcm)
    if percent < 100:
        for i, value in enumerate(samples):
            samples[i] = round(value * percent / 100)
        pcm = samples.tobytes()
    return pcm, max(map(abs, samples)) / 32768


class Audio:
    """The connection thread owns this object. Only microphone delivery is threaded."""

    def __init__(self, on_capture: Callable[[bytes, float], None], on_error: Callable[[str], None]):
        self.input_volume = 100
        self.output_volume = 100
        self._on_capture = on_capture
        self._on_error = on_error
        self._stop = Event()
        self._worker: Thread | None = None
        self._speaker: _Wave | None = None
        self._decoder: Decoder | None = None

    def start_input(self, name: str) -> None:
        self.stop_input()
        self.stop_output()
        self._stop.clear()
        resources = ExitStack()
        try:
            encoder = resources.enter_context(closing(Encoder()))
            microphone = resources.enter_context(closing(_Wave(name, capture=True)))
            worker = Thread(
                target=self._capture,
                name="FRN microphone",
                daemon=True,
                args=(resources, encoder, microphone),
            )
            worker.start()
            self._worker = worker
        except BaseException:
            resources.close()
            raise

    def _capture(self, resources: ExitStack, encoder: Encoder, microphone: _Wave) -> None:
        def send(pcm: bytes) -> None:
            scaled, level = _volume(pcm, self.input_volume)
            self._on_capture(encoder.encode(scaled), level)

        try:
            with resources:
                pending = bytearray()
                for chunk in microphone.read(self._stop):
                    pending.extend(chunk)
                    while len(pending) >= PCM_BYTES:
                        send(bytes(pending[:PCM_BYTES]))
                        del pending[:PCM_BYTES]
                if pending:
                    send(bytes(pending).ljust(PCM_BYTES, b"\0"))
        except Exception as exc:
            self._on_error(str(exc) or type(exc).__name__)

    def stop_input(self) -> None:
        # The final zero-padded frame must reach the network queue before PTT release.
        self._stop.set()
        if self._worker:
            self._worker.join()
            self._worker = None

    def play(self, frame: bytes, name: str) -> float:
        if len(frame) != GSM_BYTES:
            raise ValueError(f"В звуковом пакете FRN должно быть {GSM_BYTES} байт.")
        if self.output_volume <= 0 or self._worker:
            self.stop_output()
            return 0.0
        if self._speaker and self._speaker.name != name:
            self.stop_output()
        try:
            if self._decoder is None:
                self._decoder = Decoder()
            pcm, level = _volume(self._decoder.decode(frame), self.output_volume)
            if self._speaker is None:
                self._speaker = _Wave(name, capture=False)
            self._speaker.write(pcm)
            return level
        except Exception:
            self.stop_output()
            raise

    def stop_output(self) -> None:
        speaker, self._speaker = self._speaker, None
        decoder, self._decoder = self._decoder, None
        try:
            if speaker:
                speaker.close()
        finally:
            if decoder:
                decoder.close()

    def close(self) -> None:
        try:
            self.stop_output()
        finally:
            self.stop_input()
