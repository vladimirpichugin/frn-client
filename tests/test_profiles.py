"""Exercise profile operations through the same controls used by a Windows operator."""

import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from frnclient import protection
from frnclient.controller import Controller
from frnclient.settings import Profile, Settings
from frnclient.window import Window


@pytest.fixture
def password_store(monkeypatch):
    # Distinct synthetic blobs with the same scope requirements as the Windows provider.
    records = {}

    def seal(password, **scope):
        key = f"protected-{len(records)}"
        records[key] = password, scope
        return key

    def load(key, **scope):
        if key not in records or records[key][1] != scope:
            raise OSError("Wrong profile")
        return records[key][0]

    monkeypatch.setattr(protection, "protect", seal)
    monkeypatch.setattr(protection, "unprotect", load)
    return records


@pytest.fixture
def local_ui(root, tmp_path, password_store):
    path = tmp_path / "settings.json"
    old = Settings(
        callsign="Альфа", host="home.invalid", email="alice", city="Псков", input_volume=51
    )
    legacy = {
        key: value
        for key, value in vars(old).items()
        if key not in ("profiles", "active_profile", "auto_ping")
    }
    path.write_text(json.dumps(legacy), encoding="utf-8")
    controller = Mock(settings=Settings.load(path), path=path)
    controller.poll.return_value = []
    controller.devices.return_value = ([], [])
    controller.save.side_effect = lambda **kwargs: controller.settings.save(path)
    panel = Window(root, controller)
    panel.navigate("Подключение")
    try:
        yield panel
    finally:
        panel.close()


def enter_secret(ui, value="sample-one"):
    ui.prefs.fields["password"].set(value)
    ui.prefs.remember.set(True)
    ui.save.invoke()


def test_legacy_to_named_profiles_and_switching(local_ui, monkeypatch):
    ui = local_ui
    prefs = ui.prefs
    bar = prefs.profiles
    path = ui.controller.path
    assert "profiles" not in json.loads(path.read_text(encoding="utf-8"))
    assert bar.box.get() == "Основной"
    assert prefs.fields["city"].get() == "Псков"
    prefs.dynamic.set(True)
    prefs.vox.set(True)
    enter_secret(ui)
    first_id = bar.current.id
    monkeypatch.setattr("frnclient.profiles.simpledialog.askstring", lambda *a, **kw: "Клуб")
    bar.new.invoke()
    assert bar.box.get() == "Клуб" and len(bar.items) == 2
    assert prefs.fields["host"].get() == "home.invalid"
    for field in ("email", "callsign", "city", "password"):
        assert not prefs.fields[field].get()
    assert not prefs.remember.get() and not prefs.dynamic.get() and not prefs.vox.get()
    prefs.fields["callsign"].set("Бета")
    prefs.fields["host"].set("club.invalid")
    prefs.fields["email"].set("club-user")
    prefs.fields["port"].set(10222)
    prefs.fields["net"].set("Echo")
    prefs.fields["country"].set("Россия")
    prefs.volumes["input_volume"].set(79)
    enter_secret(ui, "sample-two")
    assert Settings.load(path).callsign == "Бета"
    assert "sample-" not in path.read_text(encoding="utf-8")
    assert "protected-" not in repr(ui.controller.settings)
    bar.box.current(0)
    bar._pick()
    assert ui.controller.settings.active_profile == first_id
    assert prefs.fields["password"].get() == "sample-one"
    assert prefs.dynamic.get() and prefs.vox.get()
    assert ui._form_endpoint() == ("home.invalid", "10024", "Test")
    assert prefs.fields["email"].get() == "alice"
    assert prefs.volumes["input_volume"].get() == 51
    assert ui.profile_label.cget("text") == "Основной"
    assert Settings.load(path) == ui.controller.settings
    ui.controller.connect.assert_not_called()
    bar.switch(bar.items[1].id)
    assert prefs.fields["password"].get() == "sample-two"
    assert ui._form_endpoint() == ("club.invalid", "10222", "Echo")
    assert prefs.volumes["input_volume"].get() == 79
    ui.connect.invoke()
    ui.controller.connect.assert_called_once_with("sample-two")
    assert all(w.instate(["disabled"]) for w in (bar.box, bar.new, bar.copy, bar.more))
    ui.on_event("state", "disconnected")
    assert bar.box.instate(["!disabled"])


def test_save_as_rename_delete_and_favorites(local_ui, monkeypatch):
    ui = local_ui
    p = ui.prefs
    bar = p.profiles
    p.add()
    enter_secret(ui)
    initial = bar.current
    names = Mock(side_effect=[" основНОЙ ", "Работа", "Смена"])
    monkeypatch.setattr("frnclient.profiles.simpledialog.askstring", names)
    bar.copy.invoke()
    assert len(bar.items) == 1
    assert "уже есть" in ui.notice.cget("text")
    p.fields["callsign"].set("Работа")
    bar.copy.invoke()
    duplicate = bar.current
    assert duplicate.id != initial.id and duplicate.protected != initial.protected
    assert p.fields["password"].get() == "sample-one"
    assert bar.items[0].connection["callsign"] == "Альфа"
    bar.rename()
    assert bar.current.id == duplicate.id and bar.current.name == "Смена"
    assert bar.current.protected == duplicate.protected
    confirm = Mock(side_effect=[False, True])
    monkeypatch.setattr("frnclient.profiles.messagebox.askyesno", confirm)
    bar.delete()
    assert len(bar.items) == 2
    bar.delete()
    assert bar.items == [initial]
    assert p.fields["password"].get() == "sample-one"
    assert Settings.load(ui.controller.path).favorites == p.favorites
    assert len(p.favorites) == 1
    assert duplicate.protected not in ui.controller.path.read_text(encoding="utf-8")


def test_failed_switch_cancel_and_discard(local_ui, monkeypatch):
    ui = local_ui
    p = ui.prefs
    bar = p.profiles
    monkeypatch.setattr("frnclient.profiles.simpledialog.askstring", lambda *a, **kw: "Second")
    bar.new.invoke()
    p.fields["callsign"].set("Not saved")
    dialog = Mock(side_effect=[None, False, True])
    monkeypatch.setattr("frnclient.profiles.messagebox.askyesnocancel", dialog)
    bar.box.current(0)
    bar._pick()
    assert bar.box.get() == "Second" and p.fields["callsign"].get() == "Not saved"
    old = ui.controller.settings
    before = Settings.load(ui.controller.path)
    ui.controller.save.side_effect = OSError("Нет места")
    bar.box.current(0)
    bar._pick()
    assert old == before and bar.box.get() == "Second"
    assert p.fields["callsign"].get() == "Not saved"
    ui.controller.save.side_effect = lambda **kwargs: old.save(ui.controller.path)
    bar.switch(bar.items[0].id)
    assert bar.box.get() == "Основной"
    assert Settings.load(ui.controller.path).profiles[1].connection["callsign"] == "Not saved"


def test_eye_hides_password_on_navigation_and_identity_change(local_ui):
    ui = local_ui
    p = ui.prefs
    p.fields["password"].set("sample")
    assert p.password_entry.cget("show")
    p.eye.invoke()
    assert not p.password_entry.cget("show") and p._mask_job
    p.eye.invoke()
    assert p.password_entry.cget("show") and not p._mask_job
    p.eye.invoke()
    ui.navigate("Звук")
    assert p.password_entry.cget("show") and p.fields["password"].get() == "sample"
    ui.navigate("Подключение")
    p.remember.set(True)
    p.eye.invoke()
    p.fields["email"].set("bob")
    assert p.password_entry.cget("show") and not p.fields["password"].get()
    assert not p.remember.get()
    p.fields["password"].set("transient")
    ui.save.invoke()
    assert not p.profiles.current.protected
    assert "transient" not in ui.controller.path.read_text(encoding="utf-8")


def test_uncheck_remember_removes_ciphertext(local_ui):
    ui = local_ui
    enter_secret(ui)
    ui.prefs.remember_button.invoke()
    ui.save.invoke()
    saved = Settings.load(ui.controller.path)
    assert not saved.profiles[0].protected
    assert "sample-one" not in ui.controller.path.read_text(encoding="utf-8")


def test_failed_password_protection_and_restore(local_ui, password_store, monkeypatch):
    ui = local_ui
    enter_secret(ui)
    original = ui.controller.path.read_bytes()
    password_store.clear()
    ui.prefs.profiles.restore_password()
    assert not ui.prefs.fields["password"].get()
    assert "прочитать" in ui.notice.cget("text")
    ui.connect.invoke()
    ui.controller.connect.assert_not_called()
    monkeypatch.setattr(protection, "protect", Mock(side_effect=OSError("DPAPI unavailable")))
    enter_secret(ui, "sample-two")
    assert "DPAPI" in ui.notice.cget("text")
    assert ui.controller.path.read_bytes() == original
    assert "sample-two" not in ui.log.get("1.0", "end")


def test_saved_password_requires_confirmation_for_replacement(local_ui, monkeypatch):
    ui = local_ui
    enter_secret(ui)
    p = ui.prefs
    p.choose(dict(host="new.invalid", port=10025, net="Test"))
    confirm = Mock(return_value=False)
    monkeypatch.setattr("frnclient.window.messagebox.askyesno", confirm)
    ui.connect.invoke()
    assert "Сохранить как" in confirm.call_args.args[1]
    ui.controller.connect.assert_not_called()
    assert Settings.load(ui.controller.path).host == "home.invalid"
    confirm.return_value = True
    ui.connect.invoke()
    ui.controller.connect.assert_called_once_with("")
    assert not Settings.load(ui.controller.path).profiles[0].protected


def test_temporary_port_edit_does_not_silently_remove_saved_password(local_ui, monkeypatch):
    ui = local_ui
    enter_secret(ui)
    original = ui.controller.path.read_bytes()
    p = ui.prefs
    p.fields["port"].set(10025)
    p.fields["port"].set(10024)
    assert not p.fields["password"].get() and not p.remember.get()
    confirm = Mock(side_effect=[False, True])
    monkeypatch.setattr("frnclient.window.messagebox.askyesno", confirm)
    ui.connect.invoke()
    ui.controller.connect.assert_not_called()
    p.profiles.revert()
    assert p.fields["password"].get() == "sample-one" and p.remember.get()
    assert ui.controller.path.read_bytes() == original
    ui.connect.invoke()
    ui.controller.connect.assert_called_once_with("sample-one")


def test_save_as_keeps_volatile_password_in_form_only(local_ui, monkeypatch):
    ui = local_ui
    p = ui.prefs
    p.fields["password"].set("transient")
    monkeypatch.setattr("frnclient.profiles.simpledialog.askstring", lambda *a, **kw: "New")
    p.profiles.copy.invoke()
    assert p.fields["password"].get() == "transient"
    assert not p.remember.get() and not p.profiles.current.protected
    assert "transient" not in ui.controller.path.read_text(encoding="utf-8")
    p.profiles.switch(p.profiles.items[0].id)
    assert not p.fields["password"].get()


def test_offline_preview_matches_next_connection_after_network_switch(local_ui):
    ui = local_ui
    ui.connect.invoke()
    ui.on_event("state", "connected")
    ui.on_event("session", dict(net="Echo", id="001", role="OK", motd=""))
    ui.on_event("state", "disconnected")
    assert ui.air.net.get() == ui.prefs.fields["net"].get() == "Echo"
    ui.prefs.add()
    assert Settings.load(ui.controller.path).net == "Test"
    ui.connect.invoke()
    assert Settings.load(ui.controller.path).net == "Echo"


def test_catalog_favorite_saved_without_persisting_edited_identity(local_ui):
    ui = local_ui
    p = ui.prefs
    p.fields["email"].set("unfinished")
    row = dict(host="Radio.example", port=10024, net="Москва", country="Россия", count=2)
    assert p.toggle_favorite(row) == [dict(host="Radio.example", port=10024, net="Москва")]
    saved = Settings.load(ui.controller.path)
    assert saved.email == "alice" and saved.favorites == p.favorites
    ui.controller.save.side_effect = OSError("Нет места")
    with pytest.raises(OSError):
        p.toggle_favorite(row)
    assert p.favorites == saved.favorites == ui.controller.settings.favorites
    ui.controller.save.side_effect = lambda **kwargs: ui.controller.settings.save(
        ui.controller.path
    )
    assert p.toggle_favorite(dict(row, host="radio.example", net="москва")) == []


def test_reject_arbitrary_profile_fields_and_duplicate_ids(tmp_path):
    cfg = Settings()
    profile = Profile("Test", cfg.connection())
    cfg.profiles = [profile]
    cfg.active_profile = profile.id
    path = tmp_path / "settings.json"
    cfg.save(path)
    for invalid in (
        replace(profile, connection=dict(profile.connection, password="no")),
        replace(profile, name="  "),
        replace(profile, id=""),
        replace(profile, protected=23),
    ):
        with pytest.raises(ValueError):
            replace(cfg, profiles=[invalid]).save(path)
    with pytest.raises(ValueError):
        replace(cfg, profiles=[profile, replace(profile, name="Другой")]).save(path)
    with pytest.raises(ValueError):
        replace(cfg, active_profile="missing").save(path)
    assert Settings.load(path) == cfg


def test_only_active_registration_enters_session(local_ui, monkeypatch):
    ui = local_ui
    enter_secret(ui)
    with_controller = Controller(ui.controller.path, audio_factory=object)
    try:
        post = Mock()
        monkeypatch.setattr(with_controller, "_post", post)
        with_controller.connect("sample-one")
        active = post.call_args.args[1]
        assert active.email == "alice" and not active.profiles and not active.active_profile
        with_controller.switch_net("Echo")
        assert with_controller.settings.net == "Test"
    finally:
        monkeypatch.undo()
        with_controller.close()
