"""Use synthetic FRN credentials and no profile files or network connections."""

import base64
import ctypes as ct
import tkinter as tk
from unittest.mock import Mock

import pytest

from frnclient import protection
from frnclient.settings import Settings
from frnclient.window import Window

SCOPE = dict(
    profile_id="test-profile",
    host="FRN.example.test",
    port=10024,
    email="Tester@example.test",
    dynamic=False,
)
PASSWORD = "  Только для теста 🎙  "
OTHER_SCOPES = (
    {"profile_id": "other-profile"},
    {"host": "other.example.test"},
    {"port": 10025},
    {"email": "tester@example.test"},
    {"dynamic": True},
)


@pytest.fixture
def windows_blob():
    try:
        return protection.protect(PASSWORD, **SCOPE)
    except OSError as exc:
        if exc.errno == 2:
            pytest.skip("Windows DPAPI is unavailable for this account (Win32 error 2)")
        raise


def test_windows_dpapi_profile_round_trip(windows_blob):
    blob = windows_blob
    assert PASSWORD.encode() not in base64.b64decode(blob, validate=True)
    assert protection.unprotect(blob, **(SCOPE | {"host": "frn.example.test"})) == PASSWORD
    for changed in OTHER_SCOPES:
        with pytest.raises(OSError) as error:
            protection.unprotect(blob, **(SCOPE | changed))
        assert PASSWORD not in str(error.value) and blob not in str(error.value)


@pytest.mark.usefixtures("windows_blob")
def test_restart_restores_only_selected_windows_registration(root, tmp_path):
    path = tmp_path / "settings.json"

    def open_ui():
        top = tk.Toplevel(root)
        top.withdraw()
        control = Mock(settings=Settings.load(path))
        control.poll.return_value = []
        control.save.side_effect = lambda **kw: control.settings.save(path)
        return Window(top, control)

    ui = open_ui()
    try:
        p = ui.prefs
        p.fields["email"].set("first")
        p.fields["password"].set(PASSWORD)
        p.remember.set(True)
        ui.save.invoke()
        p.profiles._ask_name = Mock(return_value="Радиоклуб")
        p.profiles.new.invoke()
        p.fields["email"].set("other")
        p.fields["password"].set("second-secret")
        p.remember.set(True)
        ui.save.invoke()
    finally:
        ui.close()
    saved = path.read_text(encoding="utf-8")
    assert PASSWORD not in saved and "second-secret" not in saved
    ui = open_ui()
    try:
        p = ui.prefs
        assert p.profiles.current.name == "Радиоклуб"
        assert p.fields["email"].get() == "other" and p.fields["password"].get() == "second-secret"
        assert p.password_entry.cget("show")
        p.profiles.switch(p.profiles.items[0].id)
        assert p.fields["email"].get() == "first" and p.fields["password"].get() == PASSWORD
        ui.controller.connect.assert_not_called()
    finally:
        ui.close()


def test_scope_preserves_field_boundaries_and_account_case():
    scope = protection._scope(**SCOPE)
    assert scope == protection._scope(**(SCOPE | {"host": "frn.example.test"}))
    for changed in OTHER_SCOPES:
        assert scope != protection._scope(**(SCOPE | changed))
    left = protection._scope("a|b", "c", 1, "", False)
    assert left != protection._scope("a", "b|c", 1, "", False)


@pytest.mark.parametrize("blob", [None, "", "!!!", "TQ==\n", "TR==", PASSWORD])
def test_invalid_base64_never_reaches_windows(blob, monkeypatch):
    load = Mock(side_effect=AssertionError("unexpected DPAPI call"))
    monkeypatch.setattr(protection, "_functions", load)
    with pytest.raises(ValueError, match="повреждён") as error:
        protection.unprotect(blob, **SCOPE)
    assert PASSWORD not in str(error.value)


def test_provider_failure_has_no_plaintext_fallback(monkeypatch):
    api = Mock()
    api.CryptProtectData.return_value = False
    api.CryptUnprotectData.return_value = False
    monkeypatch.setattr(ct, "WinDLL", Mock(return_value=api))
    blob = base64.b64encode(b"fake-blob").decode("ascii")
    for call, data in ((protection.protect, PASSWORD), (protection.unprotect, blob)):
        with pytest.raises(OSError, match="DPAPI") as error:
            call(data, **SCOPE)
        assert data not in str(error.value)
    for operation in (api.CryptProtectData, api.CryptUnprotectData):
        source, description, entropy, reserved, prompt, flags, _ = operation.call_args.args
        assert source and entropy
        assert description is reserved is prompt is None
        assert flags == 1  # UI forbidden, no machine-wide protection.
    api.LocalFree.assert_not_called()


@pytest.mark.parametrize("invalid", [False, True])
def test_decrypted_windows_memory_is_cleared_and_freed_even_on_decode_failure(monkeypatch, invalid):
    payload = b"\xff" if invalid else PASSWORD.encode()
    native = ct.create_string_buffer(payload)

    def unprotect(source, description, entropy, reserved, prompt, flags, output):
        binding = ct.cast(entropy, ct.POINTER(protection._Blob)).contents
        assert ct.string_at(binding.data, binding.size) == protection._scope(**SCOPE)
        result = ct.cast(output, ct.POINTER(protection._Blob)).contents
        result.data = ct.addressof(native)
        result.size = len(payload)
        return True

    api = Mock()
    api.CryptUnprotectData.side_effect = unprotect
    monkeypatch.setattr(ct, "WinDLL", Mock(return_value=api))
    blob = base64.b64encode(b"fake-blob").decode("ascii")
    if invalid:
        with pytest.raises(ValueError, match="повреждён"):
            protection.unprotect(blob, **SCOPE)
    else:
        assert protection.unprotect(blob, **SCOPE) == PASSWORD
    api.LocalFree.assert_called_once_with(ct.addressof(native))
    assert native.raw == bytes(len(native))


def test_native_input_cleanup_and_base64_output(monkeypatch):
    encrypted = b"\x00\x80\xff\x00"
    native = ct.create_string_buffer(encrypted)
    plaintext = bytearray(PASSWORD, "utf-8")

    def protect(source, description, entropy, reserved, prompt, flags, output):
        data = ct.cast(source, ct.POINTER(protection._Blob)).contents
        assert ct.string_at(data.data, data.size) == PASSWORD.encode()
        binding = ct.cast(entropy, ct.POINTER(protection._Blob)).contents
        assert ct.string_at(binding.data, binding.size) == protection._scope(**SCOPE)
        result = ct.cast(output, ct.POINTER(protection._Blob)).contents
        result.data = ct.addressof(native)
        result.size = len(encrypted)
        return True

    api = Mock()
    api.CryptProtectData.side_effect = protect
    monkeypatch.setattr(ct, "WinDLL", Mock(return_value=api))
    blob = protection._transform(plaintext, protection._scope(**SCOPE), encrypt=True)
    assert blob == base64.b64encode(encrypted).decode("ascii")
    assert plaintext == bytes(len(plaintext))
    api.LocalFree.assert_called_once_with(ct.addressof(native))
