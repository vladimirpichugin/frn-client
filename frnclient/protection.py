"""Windows DPAPI protection for passwords saved by the current user."""

import base64
import ctypes as ct
import json
from ctypes import wintypes as wt

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_INVALID_BLOB = "Сохранённый пароль повреждён. Введите пароль заново."


class _Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("data", ct.c_void_p)]


def _scope(profile_id: str, host: str, port: int, email: str, dynamic: bool) -> bytes:
    if (
        not isinstance(profile_id, str)
        or not profile_id
        or not isinstance(host, str)
        or not host
        or type(port) is not int
        or not 1 <= port <= 65535
        or not isinstance(email, str)
        or type(dynamic) is not bool
    ):
        raise ValueError("Проверьте параметры профиля для сохранения пароля.")
    # A versioned JSON array keeps field boundaries and the exact account name.
    fields = ["frn-client/password/v1", profile_id, host.casefold(), port, email, dynamic]
    return json.dumps(fields, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _functions(encrypt: bool):
    try:
        api = ct.WinDLL("crypt32.dll", winmode=0x800, use_last_error=True)
        free = ct.WinDLL("kernel32.dll", winmode=0x800).LocalFree
        operation = api.CryptProtectData if encrypt else api.CryptUnprotectData
    except AttributeError, OSError:
        raise OSError("Служба защиты данных Windows (DPAPI) недоступна.") from None
    operation.argtypes = [
        ct.POINTER(_Blob),
        wt.LPCWSTR if encrypt else ct.POINTER(wt.LPWSTR),
        ct.POINTER(_Blob),
        ct.c_void_p,
        ct.c_void_p,
        wt.DWORD,
        ct.POINTER(_Blob),
    ]
    operation.restype = wt.BOOL
    free.argtypes = [wt.HLOCAL]
    free.restype = wt.HLOCAL
    return operation, free


def _transform(data: bytearray, scope: bytes, *, encrypt: bool) -> str:
    source = (ct.c_ubyte * len(data)).from_buffer(data)
    entropy = ct.create_string_buffer(scope)
    input_blob = _Blob(len(data), ct.addressof(source))
    binding = _Blob(len(scope), ct.addressof(entropy))
    output = _Blob()
    try:
        operation, free = _functions(encrypt)
        ok = operation(
            ct.byref(input_blob),
            None,
            ct.byref(binding),
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ct.byref(output),
        )
        if not ok or not output.data or not output.size:
            code = ct.get_last_error()
            action = "сохранить" if encrypt else "прочитать"
            raise OSError(code, f"Не удалось {action} пароль профиля в Windows (DPAPI {code}).")
        result = ct.memoryview_at(output.data, output.size, readonly=True)
        if encrypt:
            return base64.b64encode(result).decode("ascii")
        try:
            return str(result, "utf-8")
        except UnicodeDecodeError:
            raise ValueError(_INVALID_BLOB) from None
    finally:
        ct.memset(source, 0, len(data))
        if output.data:
            ct.memset(output.data, 0, output.size)
            free(output.data)


def protect(
    password: str, *, profile_id: str, host: str, port: int, email: str, dynamic: bool
) -> str:
    scope = _scope(profile_id, host, port, email, dynamic)
    if not isinstance(password, str) or not password:
        raise ValueError("Введите пароль для сохранения.")
    try:
        data = bytearray(password, "utf-8")
    except UnicodeEncodeError:
        raise ValueError("Проверьте символы в пароле.") from None
    return _transform(data, scope, encrypt=True)


def unprotect(
    blob: str, *, profile_id: str, host: str, port: int, email: str, dynamic: bool
) -> str:
    scope = _scope(profile_id, host, port, email, dynamic)
    if not isinstance(blob, str) or not blob:
        raise ValueError(_INVALID_BLOB)
    try:
        data = base64.b64decode(blob, validate=True)
    except ValueError:
        raise ValueError(_INVALID_BLOB) from None
    if base64.b64encode(data).decode("ascii") != blob:
        raise ValueError(_INVALID_BLOB)
    return _transform(bytearray(data), scope, encrypt=False)
