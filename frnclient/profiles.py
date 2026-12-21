"""Named connection profiles in the Tk client."""

import tkinter as tk
from dataclasses import replace
from tkinter import messagebox, simpledialog, ttk

from . import protection
from .settings import PROFILE_FIELDS, Profile, Settings, clean
from .style import FONT, card


class ProfileBar:
    def __init__(self, page, prefs):
        self.prefs = prefs
        self.ui = prefs.ui
        settings = self.ui.controller.settings
        self.items = settings.profiles or [Profile("Основной", settings.connection())]
        self.current = next(
            (p for p in self.items if p.id == settings.active_profile), self.items[0]
        )

        frame = card(page, row=0)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="Профиль", style="Heading.TLabel").grid(row=0, column=0, padx=(0, 12))
        self.box = ttk.Combobox(frame, state="readonly", width=1, exportselection=False)
        self.box.grid(row=0, column=1, sticky="ew")
        self.box.bind("<MouseWheel>", lambda e: "break")
        self.box.bind("<<ComboboxSelected>>", self._pick)
        self.new = ttk.Button(frame, text="Новый…", command=lambda: self.ui.request(self.create))
        self.new.grid(row=0, column=2, padx=(10, 0))
        self.copy = ttk.Button(
            frame, text="Сохранить как…", command=lambda: self.ui.request(self.create, True)
        )
        self.copy.grid(row=0, column=3, padx=(8, 0))
        self.more = ttk.Menubutton(frame, text="Ещё", width=5, style="Actions.TMenubutton")
        self.more.grid(row=0, column=4, padx=(8, 0))
        self.menu = tk.Menu(self.more, tearoff=False, font=FONT)
        self.menu.add_command(label="Переименовать…", command=lambda: self.ui.request(self.rename))
        self.menu.add_command(
            label="Удалить профиль…", command=lambda: self.ui.request(self.delete)
        )
        self.menu.add_separator()
        self.menu.add_command(label="Вернуть сохранённые данные…", command=self.revert)
        self.more.configure(menu=self.menu)
        self._refresh()

    def set_enabled(self, enabled):
        for widget in (self.box, self.new, self.copy, self.more):
            widget.state(["!disabled" if enabled else "disabled"])

    def _refresh(self):
        self.box.configure(values=[p.name for p in self.items])
        self.box.current(self.items.index(self.current))
        self.menu.entryconfigure(1, state="normal" if len(self.items) > 1 else "disabled")
        self.ui.profile_label.configure(text=self.current.name)

    def restore_password(self):
        self.prefs.clear_password()
        self.prefs.password_reset = False
        self.prefs.password_changed = False
        item = self.current
        if not item.protected:
            return
        self.prefs.remember.set(True)
        try:
            if self.prefs.dynamic.get() != item.connection["dynamic"]:
                raise ValueError("Проверьте способ входа.")
            password = protection.unprotect(item.protected, **item.scope())
            clean(password, "Пароль", 256)
        except ValueError, OSError:
            self.ui._show(
                "Не удалось прочитать пароль профиля. Введите его заново или снимите флажок сохранения.",
                True,
            )
        else:
            self.prefs.fields["password"].set(password)
        self.prefs.password_changed = False

    def snapshot(self, values, *, name=None):
        data = {key: values[key] for key in PROFILE_FIELDS}
        item = Profile(name, data) if name else replace(self.current, connection=data, protected="")
        item.validate()
        if self.prefs.remember.get():
            password = self.prefs.fields["password"].get()
            clean(password, "Пароль", 256)
            if not password:
                raise ValueError("Введите пароль или снимите флажок «Запомнить пароль».")
            if (
                self.current.protected
                and self.current.scope() == item.scope()
                and not self.prefs.password_changed
            ):
                item = replace(item, protected=self.current.protected)
            else:
                item = replace(item, protected=protection.protect(password, **item.scope()))
        return item

    def updated(self, item):
        return [item if p.id == item.id else p for p in self.items]

    def saved(self, items, item):
        self.items, self.current = items, item
        self.prefs.password_changed = False
        self.prefs.password_reset = False
        self._refresh()

    def _activate(self, items, item):
        if self.ui.state != "disconnected":
            raise ValueError("Перед сменой профиля отключитесь от сервера.")
        self.ui._commit(dict(item.connection, profiles=items, active_profile=item.id))
        self.saved(items, item)
        self.prefs.load_connection(item.connection)
        self.restore_password()

    def _ask_name(self, title, initial=""):
        self.prefs.hide_password()
        name = simpledialog.askstring(
            title, "Название профиля", initialvalue=initial, parent=self.ui.root
        )
        if name is None:
            return None
        name = clean(name.strip(), "Название профиля", 48)
        if not name:
            raise ValueError("Введите название профиля.")
        if any(
            p.name.casefold() == name.casefold() and not (initial and p.id == self.current.id)
            for p in self.items
        ):
            raise ValueError("Профиль с таким названием уже есть.")
        return name

    def _save_edits(self):
        try:
            values = self.prefs.values()
            dirty = any(values[k] != value for k, value in self.current.connection.items())
        except ValueError:
            dirty = True
        remember = self.prefs.remember.get()
        if not (
            dirty
            or remember != bool(self.current.protected)
            or (remember and self.prefs.password_changed)
        ):
            return True
        self.prefs.hide_password()
        answer = messagebox.askyesnocancel(
            "Смена профиля",
            f"Сохранить изменения профиля «{self.current.name}» перед переключением?",
            parent=self.ui.root,
            default="cancel",
        )
        if answer:
            self.ui._apply()
        return answer is not None

    def _pick(self, event=None):
        index = self.box.current()
        self._refresh()
        if index >= 0 and self.items[index].id != self.current.id:
            self.ui.request(self.switch, self.items[index].id)

    def switch(self, profile_id):
        if self._save_edits():
            item = next(p for p in self.items if p.id == profile_id)
            self._activate(self.items, item)

    def create(self, copy=False):
        if len(self.items) >= 100:
            raise ValueError("Можно сохранить до 100 профилей.")
        name = self._ask_name("Сохранить профиль как" if copy else "Новый профиль")
        if not name:
            return
        if copy:
            item = self.snapshot(self.prefs.values(), name=name)
        else:
            if not self._save_edits():
                return
            # Keep the server for a second registration, but start in PC mode
            # without an identity, a password or voice activation.
            defaults = Settings().connection()
            for key in ("host", "port", "net", "encoding"):
                defaults[key] = self.current.connection[key]
            item = Profile(name, defaults)
        # Save As keeps the current unsaved password in the form only.
        transient = self.prefs.fields["password"].get() if copy and not item.protected else ""
        self._activate([*self.items, item], item)
        if transient:
            self.prefs.fields["password"].set(transient)
        if not copy:
            self.prefs.callsign_entry.focus_set()

    def revert(self):
        self.prefs.hide_password()
        if messagebox.askyesno(
            "Вернуть сохранённые данные?",
            f"Отменить несохранённые изменения профиля «{self.current.name}», включая настройки звука?",
            parent=self.ui.root,
            default="no",
        ):
            self.prefs.load_connection(self.current.connection)
            self.restore_password()

    def rename(self):
        name = self._ask_name("Переименовать профиль", self.current.name)
        if name and name != self.current.name:
            item = replace(self.current, name=name)
            items = self.updated(item)
            self.ui._commit(dict(profiles=items, active_profile=item.id))
            self.items, self.current = items, item
            self._refresh()

    def delete(self):
        if len(self.items) < 2:
            return
        self.prefs.hide_password()
        if messagebox.askyesno(
            "Удалить профиль?",
            f"Удалить профиль «{self.current.name}» и его сохранённый пароль с этого компьютера? "
            "Регистрация на сервере и избранное сохранятся.",
            parent=self.ui.root,
            default="no",
        ):
            index = self.items.index(self.current)
            items = self.items[:index] + self.items[index + 1 :]
            self._activate(items, items[min(index, len(items) - 1)])
