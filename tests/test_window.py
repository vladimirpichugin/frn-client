"""Tk interaction tests with a simulated FRN server. No audio devices or network."""

import tkinter as tk
from unittest.mock import Mock, call

import pytest

from frnclient import __version__
from frnclient.settings import Settings, parse_address
from frnclient.window import Window


@pytest.fixture
def ui(root):
    controller = Mock()
    controller.settings = Settings()
    controller.poll.return_value = []
    controller.devices.return_value = ["Микрофон"], ["Динамики"]
    panel = Window(root, controller)
    try:
        yield panel
    finally:
        panel.close()
        controller.close.assert_called_once_with()


def _station(uid, name, status=0):
    return dict(
        id=uid,
        name=name,
        status=status,
        muted=False,
        city="Москва",
        country="Россия",
        description="",
        band="PC only",
        type="2",
    )


SELF = _station("001", "Участник 1")
PEER = _station("002", "Участник 2", 1)


def join(ui, role="OK"):
    ui.navigate("Эфир")
    ui.on_event("state", "connected")
    ui.on_event("session", dict(net="Test", id="001", role=role, motd="Добро пожаловать"))
    ui.on_event("clients", [SELF, PEER])
    ui.on_event("nets", ["Test", "Вторая сеть"])


def test_open_all_pages_and_about_menu(ui, monkeypatch):
    assert ui.current == "Подключение"
    assert ui.version.cget("text") == f"Версия {__version__}"
    assert ui.about_menu.entrycget(2, "label") == "Автор: Vladimir Pichugin"
    links = []
    monkeypatch.setattr("frnclient.window.os.startfile", links.append)
    ui.about_menu.invoke(4)
    ui.about_menu.invoke(5)
    assert links == ["mailto:vladimir@pichug.in", "https://github.com/vladimirpichugin/frn-client"]
    for title in ui.pages:
        ui.nav[title].invoke()
        assert ui.title.cget("text") == title
        assert ui.nav[title].instate(["selected"])
    ui.controller.directory.assert_not_called()
    ui.controller.connect.assert_not_called()


def test_inline_password_does_not_follow_endpoint_or_auth_changes(ui):
    p = ui.prefs
    assert p.manager.instate(["disabled"])
    for key, value in (("host", "host.invalid"), ("port", "10025")):
        p.fields["password"].set("test-only")
        p.fields[key].set(value)
        assert not p.fields["password"].get()
    p.fields["password"].set("test-only")
    p.manager.invoke()
    assert p.dynamic.get() and not p.fields["password"].get()
    assert "sysman.freeradionetwork.eu" in p.explanation.cget("text")
    p.fields["password"].set("test-only")
    p.manager.invoke()
    assert not p.dynamic.get() and not p.fields["password"].get()
    p.fields["password"].set("test-only")
    p.fields["callsign"].set("Оператор")
    ui.connect.invoke()
    ui.controller.connect.assert_called_once_with("test-only")
    assert not hasattr(ui.controller.settings, "password")
    ui.on_event("error", "test-only")
    assert "test-only" not in ui.log.get("1.0", "end")
    assert "test-only" not in ui.notice.cget("text")


def test_paste_address_reuses_connection_form_without_connecting(ui, monkeypatch):
    p = ui.prefs
    p.add()
    ui.controller.save.assert_called_once_with(update_audio=False)
    ui.controller.save.reset_mock()
    p.fields["host"].set("previous.invalid")
    p.dynamic.set(True)
    p.fields["password"].set("test-only")
    p.fields["callsign"].set("Оператор")
    monkeypatch.setattr(ui.root, "clipboard_get", lambda: "  [::1]:10025 / Сеть / Центр\r\n")
    p.paste.invoke()
    assert ui._form_endpoint() == ("::1", "10025", "Сеть / Центр")
    assert not p.fields["password"].get() and not p.dynamic.get()
    assert p.fields["callsign"].get() == "Оператор"
    assert not p.favorite.get() and p.remove.instate(["disabled"])
    ui.controller.connect.assert_not_called()
    ui.controller.save.assert_not_called()
    p.add()
    assert p.favorite.get() == "[::1]:10025  /  Сеть / Центр"
    ui.save.invoke()
    assert ui.air.server.cget("text") == "[::1]:10025"


def test_paste_without_network_keeps_current_room_and_room_change_keeps_password(ui, monkeypatch):
    copied = Mock(side_effect=["frn.invalid:10024", "frn.invalid:10024 / Echo"])
    monkeypatch.setattr(ui.root, "clipboard_get", copied)
    ui.prefs.paste.invoke()
    assert ui._form_endpoint() == ("frn.invalid", "10024", "Test")
    ui.prefs.fields["password"].set("test-only")
    ui.prefs.paste.invoke()
    assert ui._form_endpoint() == ("frn.invalid", "10024", "Echo")
    assert ui.prefs.fields["password"].get() == "test-only"
    ui.controller.connect.assert_not_called()


def test_invalid_or_empty_clipboard_preserves_all_fields_and_hides_input(ui, monkeypatch):
    ui.prefs.fields["password"].set("test-only")
    copied = Mock(side_effect=["private@host:10024 / Test", tk.TclError("private")])
    monkeypatch.setattr(ui.root, "clipboard_get", copied)
    for _ in range(2):
        ui.prefs.paste.invoke()
        assert ui._form_endpoint() == ("127.0.0.1", "10024", "Test")
        assert ui.prefs.fields["password"].get() == "test-only"
        assert ui.notice.cget("text") and "private" not in ui.notice.cget("text")
        assert "private" not in ui.log.get("1.0", "end")
    ui.controller.connect.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "localhost",
        "host:0",
        "host:65536",
        "host:10024 / ",
        "host:10024 / test\nanother:10023",
        "host:10024 / " + "x" * 65,
        "::1:10024",
        "[invalid]:10024",
        "[::1:10024",
        "https://host:10024",
    ],
)
def test_invalid_pasted_address(text):
    with pytest.raises(ValueError):
        parse_address(text, "Test")


def test_favorites_do_not_store_account_or_auto_connect(ui):
    p = ui.prefs
    p.add()
    p.add()
    assert p.favorites == [dict(host="127.0.0.1", port=10024, net="Test")]
    p.fields["host"].set("test.invalid")
    p.fields["password"].set("test-only")
    p.favorite.current(0)
    p._pick(None)
    assert p.fields["host"].get() == "127.0.0.1"
    assert not p.fields["password"].get()
    ui.save.invoke()
    assert ui.controller.settings.favorites == p.favorites
    p.remove.invoke()
    ui.save.invoke()
    assert not ui.controller.settings.favorites
    ui.controller.connect.assert_not_called()


def test_directory_selects_without_connecting(ui, monkeypatch):
    from frnclient.controls import Directory

    def hidden(window):
        window.attributes("-alpha", 0.0)

    monkeypatch.setattr(Directory, "deiconify", hidden)
    ui.prefs._directory()
    ui.controller.directory.assert_called_once_with()
    ui.on_event(
        "directory",
        [
            dict(host="first.invalid", port=10024, net="Test", count=4),
            dict(host="second.invalid", port=12345, net="Сеть", count=1),
        ],
    )
    directory = ui.prefs.directory
    directory.search.set("вторая")
    assert not directory.tree.get_children()
    directory.search.set("СЕТЬ")
    (row,) = directory.tree.get_children()
    directory.tree.selection_set(row)
    directory.select()
    assert ui._form_endpoint() == ("second.invalid", "12345", "Сеть")
    ui.controller.connect.assert_not_called()


def test_remember_auto_ping_without_saving_pending_form_changes(ui, monkeypatch):
    monkeypatch.setattr("frnclient.directory.Directory.deiconify", lambda dialog: None)
    ui.prefs.fields["email"].set("draft")
    ui.prefs._directory()
    ui.prefs.directory.auto_button.invoke()
    assert ui.controller.settings.auto_ping
    assert ui.controller.settings.email == ""
    ui.prefs.directory.destroy()
    ui.prefs._directory()
    row = dict(host="test.invalid", port=10024, net="Test", count=0)
    ui.on_event("directory", [row])
    ui.controller.measure_directory.assert_called_once_with([row])
    ui.prefs.directory.destroy()


def test_failed_settings_write_does_not_retarget_connection(ui):
    ui.prefs.fields["host"].set("test.invalid")
    ui.prefs.fields["callsign"].set("Оператор")
    ui.controller.save.side_effect = OSError("Нет места")
    ui.connect.invoke()
    assert ui.controller.settings.host == "127.0.0.1"
    ui.controller.connect.assert_not_called()
    assert "Нет места" in ui.notice.cget("text")


def test_ptt_stops_on_focus_loss_navigation_and_close(ui):
    join(ui)
    air = ui.air
    air.press("space")
    air.press("space")
    air.release("mouse")
    ui.controller.ptt.assert_called_once_with(True)
    ui.root.winfo_id()
    ui.root.event_generate("<FocusOut>")
    assert not air.held
    air.press("mouse")
    ui.navigate("Звук")
    air.press("space")
    assert ui.controller.ptt.call_args_list == [call(True), call(False)] * 2
    ui.navigate("Эфир")
    air.press("mouse")
    ui.close()
    assert ui.controller.ptt.call_args_list == [call(True), call(False)] * 3


def test_status_restore_and_mute_prevent_ptt(ui):
    join(ui)
    for status in (1, 2):
        ui.on_event("status", status)
        ui.air.press("space")
        assert ui.air.status.current() == status
        assert ui.air.ptt.instate(["disabled"])
    ui.on_event("status", 0)
    ui.on_event("clients", [dict(SELF, muted=True)])
    ui.air.press("mouse")
    ui.controller.ptt.assert_not_called()
    ui.on_event("clients", [SELF])
    ui.air.press("space")
    ui.on_event("state", "retrying")
    assert ui.controller.ptt.call_args_list == [call(True), call(False)]
    assert not ui.air.held


def test_private_recipient_survives_reordering_and_cannot_fall_back_to_room(ui):
    join(ui)
    a = ui.air
    a.tree.selection_set("002")
    a._private()
    a.entry.insert(0, "Первое")
    ui.on_event("clients", [PEER, SELF, _station("003", PEER["name"])])
    a.send.invoke()
    ui.controller.send_text.assert_called_once_with("Первое", "002")
    a.entry.insert(0, "Второе")
    ui.on_event("clients", [SELF])
    a.send.invoke()
    ui.controller.send_text.assert_called_once()
    a.entry.insert(0, "Общее")
    a.send.invoke()
    ui.controller.send_text.assert_called_with("Общее", "")
    ui.on_event("chat", dict(sender="Оператор", text="Ответ", private=True))
    assert "Ответ" in a.transcript.get("1.0", "end")
    assert a.transcript.tag_ranges("private")


def test_speaker_and_admin_actions_only_for_other_users(ui, monkeypatch):
    join(ui, role="ADMIN")
    a = ui.air
    ui.on_event("speaker", "002")
    assert a.tree.tag_has("speaker", "002")
    ui.on_event("speaker", "")
    assert not a.tree.tag_has("speaker", "002")
    a.tree.selection_set("001")
    a._selection()
    assert a.actions.instate(["disabled"])
    a.tree.selection_set("002")
    a._selection()
    monkeypatch.setattr("frnclient.air.messagebox.askyesno", lambda *a, **kw: False)
    a.menu.invoke(2)
    ui.controller.moderate.assert_not_called()
    monkeypatch.setattr("frnclient.air.messagebox.askyesno", lambda *a, **kw: True)
    a.menu.invoke(2)
    ui.controller.moderate.assert_called_once_with("mute", "002")


def test_network_switch_does_not_overwrite_pending_server(ui):
    join(ui)
    ui.air.net.current(1)
    ui.air._switch(None)
    ui.controller.switch_net.assert_called_once_with("Вторая сеть")
    ui.on_event("session", dict(net="Вторая сеть", role="OK", motd="", id="001"))
    assert ui.prefs.fields["net"].get() == "Вторая сеть"
    ui.prefs.choose(dict(host="test.invalid", port=10024, net="Другая"))
    ui.on_event("session", dict(net="Test", role="OK", motd="", id="001"))
    assert ui.prefs.fields["net"].get() == "Другая"


def test_audio_devices_and_levels(ui):
    ui.navigate("Звук")
    for box in ui.prefs.devices.values():
        box.current(1)
    ui.prefs.vox.set(True)
    ui.prefs.volumes["threshold"].set(17)
    ui.save.invoke()
    settings = ui.controller.settings
    assert (settings.input_device, settings.output_device) == ("Микрофон", "Динамики")
    assert settings.vox and settings.threshold == 17
    ui.controller.devices.return_value = ([], [])
    ui.prefs.refresh_devices()
    assert "Недоступно" in ui.prefs.devices["input_device"].get()
    assert ui.prefs.values()["input_device"] == "Микрофон"
    ui.on_event("level", (0.5, 0))
    assert ui.air.levels.lit[0] > 0
    assert ui.air.levels.lit[1] == 0


def test_press_from_initial_focus_and_chat_typing(ui):
    # The application's toplevel initially owns keyboard focus, even before a
    # keyboard shortcut or click. Map an invisible window to exercise real Tk events.
    root = ui.root
    root.attributes("-alpha", 0.0)
    root.deiconify()
    join(ui)
    root.update()
    # Tk does not deliver synthetic keystrokes to an unfocused Windows app.
    root.focus_force()
    root.update()
    assert root.focus_get() == root
    button = ui.air.ptt
    button.event_generate("<ButtonPress-1>", x=6, y=6)
    root.update()
    assert ui.air.held == "mouse"
    button.event_generate("<ButtonRelease-1>", x=6, y=6)
    root.update()
    assert not ui.air.held
    button.event_generate("<KeyPress-space>")
    root.update()
    assert ui.air.held == "space"
    button.event_generate("<KeyRelease-space>")
    root.update()
    ui.air.entry.focus_set()
    root.update()
    ui.air.entry.event_generate("<KeyPress-space>")
    ui.air.entry.event_generate("<KeyRelease-space>")
    root.update()
    assert ui.controller.ptt.call_args_list == [call(True), call(False)] * 2


def test_admin_can_unblock_an_absent_user_only_after_confirmation(ui, monkeypatch):
    join(ui, role="NETOWNER")
    ui.on_event("blocked", ["user-003"])
    a = ui.air
    assert a.actions.instate(["!disabled"])
    assert "Блокировки" in a.actions.cget("text")
    dialog = Mock(return_value=False)
    monkeypatch.setattr("frnclient.air.messagebox.askyesno", dialog)
    a.unblock_menu.invoke(0)
    ui.controller.moderate.assert_not_called()
    assert dialog.call_args.kwargs["default"] == "no"
    assert "user-003" in dialog.call_args.args[1]
    dialog.return_value = True
    a.unblock_menu.invoke(0)
    ui.controller.moderate.assert_called_once_with("unblock", "user-003")
    ui.on_event("state", "disconnected")
    assert not a.blocked
    join(ui)
    ui.on_event("blocked", ["user-003"])
    assert a.actions.instate(["disabled"])
    a._unblock("user-003")
    ui.controller.moderate.assert_called_once()


def test_gateway_explicit_confirmation_and_locked_controls(ui, monkeypatch):
    p = ui.prefs
    p.fields["callsign"].set("Станция")
    ui.navigate("Звук")
    p.gateway.set(True)
    assert p.autojoin.instate(["disabled"])
    assert not p.values()["reconnect"]
    p.band.set("446.03125FM CTC131.8")
    p.vox.set(True)
    p.devices["input_device"].current(1)
    p.devices["output_device"].current(1)
    confirm = Mock(return_value=False)
    monkeypatch.setattr("frnclient.window.messagebox.askyesno", confirm)
    ui.connect.invoke()
    ui.controller.connect.assert_not_called()
    assert confirm.call_args.kwargs["default"] == "no"
    assert all(
        value in confirm.call_args.args[1]
        for value in ("Микрофон", "Динамики", p.band.get(), "передачу")
    )
    confirm.return_value = True
    ui.connect.invoke()
    ui.controller.connect.assert_called_once()
    join(ui)
    assert "Радиошлюз" in ui.air.connection.cget("text")
    confirm.return_value = False
    ui.air.net.current(1)
    ui.air._switch(None)
    ui.controller.switch_net.assert_not_called()
    assert ui.air.net.get() == "Test"
    ui.navigate("Звук")
    ui.controller.save.reset_mock()
    p.vox.set(False)
    ui.save.invoke()
    ui.controller.save.assert_not_called()
    assert ui.controller.settings.vox
    p.vox.set(True)
    p.devices["output_device"].current(0)
    ui.save.invoke()
    ui.controller.save.assert_not_called()
    assert ui.controller.settings.output_device == "Динамики"
    assert "отключитесь" in ui.notice.cget("text")


def test_active_pc_session_cannot_change_to_gateway(ui):
    join(ui)
    ui.navigate("Звук")
    ui.prefs.gateway.set(True)
    ui.save.invoke()
    ui.controller.save.assert_not_called()
    assert not ui.controller.settings.gateway
    assert "отключитесь" in ui.notice.cget("text")


def test_public_password_disabled_for_local_servers_and_during_sessions(ui, monkeypatch):
    dialog = Mock(return_value=True)
    monkeypatch.setattr("frnclient.window.messagebox.askyesno", dialog)
    p = ui.prefs
    assert p.request_password.cget("text") == "Запросить пароль FRN…"
    for host in ("", "localhost", "127.0.0.1", "::1", "test.invalid"):
        p.fields["host"].set(host)
        assert p.request_password.instate(["disabled"])
        p.request_password.invoke()
    p.manager.invoke()
    assert p.request_password.instate(["!disabled"])
    for state in ("connecting", "connected", "retrying"):
        ui.on_event("state", state)
        assert p.request_password.instate(["disabled"])
        p.request_password.invoke()
    ui.on_event("state", "disconnected")
    assert p.request_password.instate(["!disabled"])
    p.fields["host"].set("localhost")
    assert p.request_password.instate(["disabled"])
    dialog.assert_not_called()
    ui.controller.request_account.assert_not_called()


@pytest.mark.parametrize("gateway", [False, True])
def test_public_account_request_confirms_exact_profile_without_password(ui, monkeypatch, gateway):
    p = ui.prefs
    p.fields["host"].set("test.invalid")
    p.manager.invoke()
    p.gateway.set(gateway)
    p.band.set("446.03125FM CTC131.8")
    fields = dict(
        callsign="Тест",
        email="operator@example.invalid",
        city="Город",
        country="Страна",
        description="Описание станции",
    )
    for key, value in fields.items():
        p.fields[key].set(value)
    p.fields["password"].set("test-only")
    dialog = Mock(return_value=False)
    monkeypatch.setattr("frnclient.window.messagebox.askyesno", dialog)
    p.request_password.invoke()
    ui.controller.request_account.assert_not_called()
    assert dialog.call_args.kwargs["default"] == "no"
    text = dialog.call_args.args[1]
    assert "sysman.freeradionetwork.eu:10025" in text
    assert "без шифрования" in text
    assert all(v in text for v in fields.values())
    assert (p.band.get() if gateway else "PC Only") in text
    assert "test-only" not in text
    dialog.return_value = True
    p.request_password.invoke()
    ui.controller.request_account.assert_called_once()
    (profile,) = ui.controller.request_account.call_args.args
    assert isinstance(profile, Settings)
    assert profile == Settings(**p.values())
    assert not hasattr(profile, "password")
    assert ui.controller.settings == Settings()
    ui.controller.connect.assert_not_called()
    ui.controller.save.assert_not_called()
    success = Mock()
    monkeypatch.setattr("frnclient.window.messagebox.showinfo", success)
    ui.on_event("account", "Проверьте почту.")
    assert success.call_args.args[1] == "Проверьте почту."
