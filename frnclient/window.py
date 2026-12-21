"""Main Tk thread. Credentials, network events and microphone controls stay separate."""

import os
import tkinter as tk
from dataclasses import replace
from datetime import datetime
from tkinter import messagebox, ttk

from PIL import ImageTk

from . import __version__
from .air import Air
from .controls import Preferences
from .dpi import available_size, layout_metrics, window_dimensions, window_dpi
from .settings import PROFILE_FIELDS, format_address
from .style import ACCENT, BOLD, FONT, INK, LOG, NAVY, card, configure, icon_image

_APP = "FRN Client"
_EMAIL = "vladimir@pichug.in"
_REPOSITORY = "vladimirpichugin/frn-client"
_PAGES = ("Эфир", "Подключение", "Звук", "Диагностика")


class Window:
    def __init__(self, root, controller):
        self.root = root
        self.controller = controller
        self.current = ""
        self.state = "disconnected"
        self.closed = False
        self._timer = None
        self._notice_timer = None
        self.dpi = window_dpi(root)
        self.scale, minimum, size = window_dimensions(self.dpi, available_size(root, self.dpi))
        root.title(_APP)
        configure(root, self.scale)
        self.image = ImageTk.PhotoImage(icon_image(), master=root)
        root.iconphoto(True, self.image)
        root.rowconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)
        self._sidebar()
        main = ttk.Frame(root, padding=(24, 20))
        main.grid(row=0, column=1, sticky="nsew")
        main.rowconfigure(1, weight=1)
        main.columnconfigure(0, weight=1)
        self._header(main)
        self.air = Air(main, self)
        self._active = (
            controller.settings.host,
            str(controller.settings.port),
            controller.settings.net,
        )
        self.prefs = Preferences(main, self)
        self.pages = {
            "Эфир": self.air,
            "Подключение": self.prefs.connection,
            "Звук": self.prefs.sound,
            "Диагностика": self._diagnostics(main),
        }
        self.notice = ttk.Label(
            main, foreground="white", background=NAVY, padding=(12, 8), wraplength=600
        )
        self.metrics = list(layout_metrics(root))
        self._scale(minimum, size)
        self.navigate("Эфир" if controller.settings.callsign else "Подключение")
        self.on_event("state", "disconnected")
        self.prefs.profiles.restore_password()
        self._log(f"Запущен {_APP} {__version__}.")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._timer = root.after(50, self._tick)

    def _scale(self, minimum, size):
        self.root.minsize(*minimum)
        self.root.geometry(f"{size[0]}x{size[1]}")
        self.rail.configure(width=round(212 * self.scale))
        self.mark = ImageTk.PhotoImage(icon_image(round(40 * self.scale)), master=self.root)
        self.brand.configure(image=self.mark)
        self.air.set_scale(self.scale)
        self.prefs.set_scale(self.scale)
        for setter, key, values in self.metrics:
            scaled = tuple(round(v * self.scale) for v in values)
            setter(**{key: scaled if len(scaled) > 1 else scaled[0]})

    def _check_display(self):
        dpi = window_dpi(self.root)
        if dpi != self.dpi:
            self.dpi = dpi
            logical = self.root.winfo_width() / self.scale, self.root.winfo_height() / self.scale
            self.scale, minimum, size = window_dimensions(
                dpi, available_size(self.root, dpi), logical
            )
            configure(self.root, self.scale)
            self._scale(minimum, size)

    def _sidebar(self):
        self.rail = rail = ttk.Frame(self.root, style="Rail.TFrame", padding=(14, 24, 14, 20))
        rail.grid(row=0, column=0, sticky="ns")
        rail.grid_propagate(False)
        rail.columnconfigure(0, weight=1)
        brand = ttk.Frame(rail, style="Rail.TFrame")
        brand.grid(row=0, column=0, sticky="ew", pady=(0, 30))
        self.brand = ttk.Label(brand, background=NAVY)
        self.brand.pack(side="left", padx=(0, 10))
        ttk.Label(brand, text=_APP, style="Brand.TLabel").pack(side="left")
        self.nav = {}
        for i, name in enumerate(_PAGES, 1):
            item = ttk.Button(
                rail, text=name, style="Nav.TButton", command=lambda n=name: self.navigate(n)
            )
            item.grid(row=i, column=0, sticky="ew", pady=(0, 5))
            self.nav[name] = item
        rail.rowconfigure(5, weight=1)
        profile = ttk.Frame(rail, style="Rail.TFrame")
        profile.grid(row=5, column=0, sticky="sew", padx=10, pady=(0, 20))
        ttk.Label(profile, text="Профиль", style="Version.TLabel").pack(anchor="w")
        self.profile_label = ttk.Label(
            profile, background=NAVY, foreground="white", wraplength=160, font=BOLD, cursor="hand2"
        )
        self.profile_label.pack(anchor="w", pady=(4, 0))
        self.profile_label.bind("<Button-1>", lambda e: self.navigate("Подключение"))
        self.about = ttk.Menubutton(
            rail, text="О программе", direction="above", style="About.TMenubutton"
        )
        self.about_menu = menu = tk.Menu(
            self.about,
            tearoff=False,
            background="white",
            foreground=ACCENT,
            disabledforeground=INK,
            font=FONT,
            activebackground="#e1f3f0",
            activeforeground="#15695a",
        )
        self.about.configure(menu=menu)
        self.about.grid(row=6, column=0, sticky="ew", pady=(0, 6))
        version = f"Версия {__version__}"
        self.version = ttk.Label(rail, text=version, style="Version.TLabel")
        self.version.grid(row=7, column=0, sticky="w", padx=(10, 0))
        menu.add_command(label=_APP, state="disabled", font=BOLD)
        menu.add_command(label=version, state="disabled")
        menu.add_command(label="Автор: Vladimir Pichugin", state="disabled")
        menu.add_separator()
        menu.add_command(
            label=f"Связаться: {_EMAIL}",
            command=lambda: self.request(os.startfile, f"mailto:{_EMAIL}"),
        )
        menu.add_command(
            label=f"GitHub: {_REPOSITORY}",
            command=lambda: self.request(os.startfile, f"https://github.com/{_REPOSITORY}"),
        )
        menu.add_command(label="Копировать адрес почты", command=lambda: self._copy(_EMAIL))

    def _header(self, main):
        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        header.columnconfigure(0, weight=1)
        self.title = ttk.Label(header, style="Title.TLabel")
        self.title.grid(row=0, column=0, sticky="w")
        self.save = ttk.Button(header, text="Сохранить", style="Header.TButton", command=self._save)
        self.connect = ttk.Button(
            header, text="Подключиться", style="Primary.TButton", command=self._connect
        )
        self.connect.grid(row=0, column=2, padx=10)
        self.disconnect = ttk.Button(
            header, text="Отключиться", style="Header.TButton", command=self._disconnect
        )
        self.disconnect.grid(row=0, column=3)

    def _diagnostics(self, main):
        page = ttk.Frame(main)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        frame = card(page, row=0)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        bar = ttk.Frame(frame, style="Plain.TFrame")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(bar, text="Журнал событий", style="Heading.TLabel").pack(side="left")
        ttk.Button(bar, text="Очистить", command=self._clear).pack(side="right")
        ttk.Button(
            bar, text="Копировать", command=lambda: self._copy(self.log.get("1.0", "end-1c"))
        ).pack(side="right", padx=10)
        self.log = tk.Text(
            frame,
            state="disabled",
            font=LOG,
            width=1,
            height=2,
            background="white",
            foreground=INK,
            wrap="word",
            highlightthickness=0,
            borderwidth=0,
        )
        self.log.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        self.log.tag_configure("error", foreground="#ad3030")
        scroll = ttk.Scrollbar(frame, command=self.log.yview)
        scroll.grid(row=1, column=1, sticky="ns", pady=(12, 0))
        self.log.configure(yscrollcommand=scroll.set)
        return page

    def _copy(self, text):
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self._show("Скопировано")

    def _clear(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _log(self, message, error=False):
        follow = self.log.yview()[1] >= 1
        self.log.configure(state="normal")
        self.log.insert("end", f"{datetime.now():%H:%M:%S}  {message}\n", "error" if error else ())
        if int(self.log.index("end").split(".")[0]) > 500:
            self.log.delete("1.0", "end-500l")
        self.log.configure(state="disabled")
        if follow:
            self.log.see("end")

    def _show(self, text, error=False):
        if self._notice_timer:
            self.root.after_cancel(self._notice_timer)
        self.notice.configure(text=text, background="#983428" if error else NAVY)
        self.notice.place(relx=0.5, rely=0.98, anchor="s")
        self.notice.lift()
        self._notice_timer = self.root.after(6000 if error else 2200, self.notice.place_forget)

    def navigate(self, name):
        self.air.release()
        self.prefs.hide_password()
        self.current = name
        self.title.configure(text=name)
        self.notice.place_forget()
        for key, page in self.pages.items():
            self.nav[key].state(["selected" if name == key else "!selected"])
            if key == name:
                page.grid(row=1, column=0, sticky="nsew")
            else:
                page.grid_remove()
        if name in ("Подключение", "Звук"):
            self.save.grid(row=0, column=1)
        else:
            self.save.grid_remove()
        if name == "Звук":
            self.prefs.refresh_devices()
        if name == "Эфир":
            if self.state == "disconnected":
                self._preview_connection()
            self.root.focus_set()

    def request(self, action, *args):
        try:
            action(*args)
        except (ValueError, OSError, RuntimeError) as exc:
            self.on_event("error", str(exc))
            return False
        return True

    def _apply(self, joining=False):
        self.prefs.hide_password()
        values = self.prefs.values()
        bar = self.prefs.profiles
        item = bar.snapshot(values)
        if bar.current.protected and (
            bar.current.scope() != item.scope()
            or (self.prefs.password_reset and not item.protected)
        ):
            if not messagebox.askyesno(
                "Изменить профиль?",
                f"Вы изменяли данные входа. Прежний пароль профиля «{item.name}» "
                "будет удалён.\n\nЧтобы сохранить обе регистрации, отмените действие "
                "и нажмите «Сохранить как…». Для отмены правок выберите «Ещё» → "
                "«Вернуть сохранённые данные…».\n\nЗаменить данные профиля?",
                parent=self.root,
                default="no",
                icon="warning",
            ):
                raise ValueError("Профиль не изменён.")
        items = bar.updated(item)
        self._commit(dict(values, profiles=items, active_profile=item.id), joining)
        bar.saved(items, item)

    def _commit(self, values, joining=False):
        settings = self.controller.settings
        updated = replace(settings, **values)
        if self.state != "disconnected":
            locked = (
                ("gateway", "band", "vox", "threshold", "input_device", "output_device")
                if settings.gateway
                else ("gateway",)
            )
            if any(getattr(settings, key) != getattr(updated, key) for key in locked):
                raise ValueError(
                    "Для изменения режима радиошлюза и его настроек сначала отключитесь от сервера."
                )
        updated.validate(joining=joining)
        previous = {key: getattr(settings, key) for key in values}
        for key, value in values.items():
            setattr(settings, key, value)
        connection_changed = bool(values.keys() & PROFILE_FIELDS)
        try:
            self.controller.save(update_audio=connection_changed)
        except Exception:
            for key, value in previous.items():
                setattr(settings, key, value)
            raise
        if not connection_changed:
            return
        self.air._caption()
        if self.state == "disconnected":
            self.air.server.configure(text=self.air.endpoint())
            self.air.net.set(settings.net)

    def _save(self):
        if self.request(self._apply):
            self._show("Настройки сохранены")

    def confirm_gateway(self, net=None):
        config = self.controller.settings
        if not config.gateway:
            return True
        host, port = self._active[:2] if net else (config.host, config.port)
        return messagebox.askyesno(
            "Подключить радиошлюз?",
            f"Сервер {format_address(host, port)}, сеть «{net or config.net}»\n"
            f"Канал {config.band}\n"
            f"Вход RX  {config.input_device}\n"
            f"Выход TX  {config.output_device}\n\n"
            "Звук из сети может включить передачу радиостанции через аппаратный VOX. "
            "Проверьте канал и подключение. Разрешить работу радиошлюза?",
            icon="warning",
            default="no",
            parent=self.root,
        )

    def request_account(self):
        if self.prefs.request_password.instate(["disabled"]):
            return
        profile = replace(self.controller.settings, **self.prefs.values())
        profile.validate()
        if not profile.callsign or not profile.email:
            raise ValueError("Укажите почту и позывной или имя.")
        if profile.gateway and not profile.band:
            raise ValueError("Укажите канал радиошлюза в разделе «Звук».")
        channel = profile.band if profile.gateway else "PC Only"
        confirmed = messagebox.askyesno(
            "Запросить пароль FRN?",
            "Публичный менеджер FRN sysman.freeradionetwork.eu:10025 получит "
            "эти данные без шифрования.\n\n"
            f"Почта  {profile.email}\n"
            f"Позывной или имя  {profile.callsign}\n"
            f"Канал  {channel}\n"
            f"Страна  {profile.country or '—'}\n"
            f"Город  {profile.city or '—'}\n"
            f"Описание  {profile.description or '—'}\n\n"
            "Введённый пароль в запрос не войдёт. Отправить запрос на регистрацию "
            "или получение письма с паролем?",
            icon="warning",
            default="no",
            parent=self.root,
        )
        if confirmed and self.prefs.request_password.instate(["!disabled"]):
            self.controller.request_account(profile)

    def _connect(self):
        if self.state != "disconnected":
            return
        if not self.prefs.fields["callsign"].get().strip():
            self.navigate("Подключение")
        if not self.request(self._apply, True) or not self.confirm_gateway():
            return
        if self.request(self.controller.connect, self.prefs.fields["password"].get()):
            self._active = self._form_endpoint()
            self.on_event("state", "connecting")
            self.navigate("Эфир")

    def _form_endpoint(self):
        return tuple(self.prefs.fields[k].get().strip() for k in ("host", "port", "net"))

    def _preview_connection(self):
        host, port, net = self._form_endpoint()
        self.air.server.configure(text=format_address(host, port))
        self.air.net.set(net)

    def _disconnect(self):
        self.air.release()
        self.request(self.controller.disconnect)

    def on_event(self, event, data):
        if event == "state":
            self.state = data
            offline = data == "disconnected"
            self.connect.state(["!disabled" if offline else "disabled"])
            self.disconnect.state(["disabled" if offline else "!disabled"])
            self.air.set_state(data)
            self.prefs.refresh_account()
            if offline:
                self._preview_connection()
        elif event == "account":
            if self.state == "disconnected":
                messagebox.showinfo("Запрос пароля FRN", data, parent=self.root)
            else:
                self._show(data)
        elif event in ("directory", "latency"):
            directory = self.prefs.directory
            if directory and directory.winfo_exists():
                if event == "directory":
                    directory.populate(data)
                else:
                    directory.latency(data)
        elif event in ("error", "log"):
            password = self.prefs.fields["password"].get()
            text = data.replace(password, "***") if password else data
            self._log(text, event == "error")
            if event == "error":
                self._show(text, True)
                directory = self.prefs.directory
                if (
                    directory
                    and directory.winfo_exists()
                    and data.startswith(("Каталог FRN.", "Не удалось измерить задержку"))
                ):
                    directory.error(text)
        else:
            if event == "session":
                if self._form_endpoint() == self._active:
                    self.prefs.fields["net"].set(data["net"])
                self._active = (*self._active[:2], data["net"])
            self.air.on_event(event, data)

    def _tick(self):
        self._timer = None
        try:
            self._check_display()
            for event, data in self.controller.poll():
                self.on_event(event, data)
        finally:
            if not self.closed:
                self._timer = self.root.after(50, self._tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for timer in (self._timer, self._notice_timer):
            if timer:
                self.root.after_cancel(timer)
        try:
            self.air.release()
            self.prefs.hide_password()
            self.prefs.fields["password"].set("")
            self.controller.close()
        finally:
            self.root.destroy()
