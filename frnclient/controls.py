"""Connection profiles and local audio settings for the Tk client."""

import tkinter as tk
from ipaddress import ip_address
from tkinter import ttk

from PIL import ImageTk

from .directory import Directory
from .profiles import ProfileBar
from .settings import endpoint, favorite_key, format_address, parse_address
from .style import ACCENT, card, eye_image

_ENCODINGS = {"utf-8": "UTF-8", "cp1251": "Windows-1251", "latin-1": "Latin-1"}


def combo(parent, **kwargs):
    box = ttk.Combobox(parent, state="readonly", width=1, exportselection=False, **kwargs)
    # A wheel movement must not change the server, device or private recipient.
    box.bind("<MouseWheel>", lambda e: "break")
    return box


def _server(item):
    return f"{format_address(item['host'], item['port'])}  /  {item['net']}"


class Preferences:
    def __init__(self, parent, ui):
        self.ui = ui
        settings = ui.controller.settings
        self.fields = {
            key: tk.StringVar(parent, value=getattr(settings, key))
            for key in (
                "host",
                "port",
                "net",
                "email",
                "callsign",
                "country",
                "city",
                "description",
            )
        }
        self.fields["password"] = tk.StringVar(parent)
        self.remember = tk.BooleanVar(parent)
        self.password_reset = False
        self.password_changed = False
        self._mask_job = None
        self.reconnect = tk.BooleanVar(parent, settings.reconnect)
        self.manual = tk.BooleanVar(parent, False)
        self.dynamic = tk.BooleanVar(parent, settings.dynamic)
        self.vox = tk.BooleanVar(parent, settings.vox)
        self.gateway = tk.BooleanVar(parent, settings.gateway)
        self.band = tk.StringVar(parent, settings.band)
        self.favorites = list(settings.favorites)
        self.volumes = {}
        self.devices = {}
        self.device_ids = {}
        self.directory = None
        self.connection = self._connection(parent)
        self.sound = self._sound(parent)
        self._sync_favorite()
        self._check_manager()
        self.fields["password"].trace_add("write", self._password_edited)
        self.fields["email"].trace_add("write", lambda *_: self.clear_password())
        ui.root.bind("<FocusOut>", self._focus_out, add="+")
        ui.root.bind("<Escape>", lambda e: self.hide_password(), add="+")
        self.dynamic.trace_add("write", self._manager_changed)
        for key in ("host", "port"):
            self.fields[key].trace_add("write", self._endpoint_changed)
        for key in ("host", "port", "net"):
            self.fields[key].trace_add("write", lambda *_: self._sync_favorite())
        self._set_devices(([], []), (settings.input_device, settings.output_device))

    def _field_row(self, parent, row, fields):
        line = ttk.Frame(parent, style="Plain.TFrame")
        line.grid(row=row, column=0, sticky="ew", pady=(10, 0))
        for i, (name, label, weight) in enumerate(fields):
            line.columnconfigure(i, weight=weight, uniform="field")
            gap = (0, 12) if i < len(fields) - 1 else 0
            ttk.Label(line, text=label).grid(row=0, column=i, sticky="w", padx=gap, pady=(0, 4))
            parent_field = line
            if name == "password":
                parent_field = ttk.Frame(line, style="Plain.TFrame")
                parent_field.grid(row=1, column=i, sticky="ew", padx=gap)
                parent_field.columnconfigure(0, weight=1)
            entry = ttk.Entry(parent_field, textvariable=self.fields[name], width=1)
            if name == "callsign":
                self.callsign_entry = entry
            if name == "password":
                entry.configure(show="●", exportselection=False)
                for sequence in ("<<Copy>>", "<<Cut>>"):
                    entry.bind(sequence, lambda event: "break")
                self.password_entry = entry
                entry.grid(row=0, column=0, sticky="ew")
                self.eye = ttk.Button(
                    parent_field, style="Eye.TButton", command=self.toggle_password
                )
                self.eye.grid(row=0, column=1, padx=(4, 0))
                continue
            entry.grid(row=1, column=i, sticky="ew", padx=gap)

    def set_scale(self, factor):
        self._eyes = [
            ImageTk.PhotoImage(eye_image(round(22 * factor), state), master=self.eye)
            for state in (False, True)
        ]
        self.hide_password()

    def _password_edited(self, *_):
        self.password_changed = True
        if not self.fields["password"].get():
            self.hide_password()

    def _focus_out(self, event):
        if event.widget is self.ui.root:
            self.hide_password()
        elif event.widget in (self.eye, self.password_entry):
            # A click moving focus between the input and its eye is part of editing.
            self.ui.root.after_idle(self._mask_if_outside)

    def _mask_if_outside(self):
        if not self.ui.closed and str(self.eye.tk.call("focus")) not in (
            str(self.eye),
            str(self.password_entry),
        ):
            self.hide_password()

    def toggle_password(self):
        if self._mask_job is not None:
            self.hide_password()
        else:
            self.password_entry.configure(show="")
            self.eye.configure(image=self._eyes[1], text="Скрыть пароль")
            self._mask_job = self.ui.root.after(15000, self.hide_password)
        self.password_entry.focus_set()

    def hide_password(self):
        if self._mask_job is not None:
            self.ui.root.after_cancel(self._mask_job)
            self._mask_job = None
        self.password_entry.configure(show="●")
        self.eye.configure(image=self._eyes[0], text="Показать пароль")

    def clear_password(self):
        self.hide_password()
        self.password_reset = True
        self.remember.set(False)
        self.fields["password"].set("")

    def _remember_clicked(self):
        # An explicit opt-out differs from clearing the field during an edit.
        self.password_reset = False

    def _connection(self, parent):
        page = ttk.Frame(parent)
        page.columnconfigure(0, weight=1)
        self.profiles = ProfileBar(page, self)
        server = card(page, row=1, pady=(10, 0))
        server.columnconfigure(0, weight=1)
        heading = ttk.Frame(server, style="Plain.TFrame")
        heading.grid(row=0, column=0, sticky="ew")
        ttk.Label(heading, text="Сервер FRN", style="Heading.TLabel").pack(side="left")
        ttk.Button(heading, text="Каталог серверов", command=self._directory).pack(side="right")
        self.paste = ttk.Button(
            heading, text="Вставить адрес", command=lambda: self.ui.request(self._paste_address)
        )
        self.paste.pack(side="right", padx=(0, 8))
        self._field_row(
            server, 1, (("host", "Адрес", 5), ("port", "Порт", 2), ("net", "Начальная сеть", 4))
        )

        favorites = ttk.Frame(server, style="Plain.TFrame")
        favorites.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        favorites.columnconfigure(1, weight=1)
        ttk.Label(favorites, text="Избранное").grid(row=0, column=0, padx=(0, 12))
        self.favorite = combo(favorites)
        self.favorite.grid(row=0, column=1, sticky="ew")
        self.favorite.bind("<<ComboboxSelected>>", self._pick)
        ttk.Button(favorites, text="Добавить", command=lambda: self.ui.request(self.add)).grid(
            row=0, column=2, padx=8
        )
        self.remove = ttk.Button(favorites, text="Удалить", command=self._remove)
        self.remove.grid(row=0, column=3)

        options = ttk.Frame(server, style="Plain.TFrame")
        options.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self.autojoin = ttk.Checkbutton(
            options, text="Восстанавливать соединение", variable=self.reconnect
        )
        self.autojoin.pack(side="left")
        self.encoding = combo(options, values=tuple(_ENCODINGS.values()))
        self.encoding.configure(width=15)
        self.encoding.set(_ENCODINGS[self.ui.controller.settings.encoding])
        self.encoding.pack(side="right")
        ttk.Label(options, text="Кодировка").pack(side="right", padx=(0, 10))

        account = card(page, row=2, pady=(10, 0))
        account.columnconfigure(0, weight=1)
        title = ttk.Frame(account, style="Plain.TFrame")
        title.grid(row=0, column=0, sticky="ew")
        ttk.Label(title, text="Учётная запись", style="Heading.TLabel").pack(side="left")
        self.request_password = ttk.Button(
            title,
            text="Запросить пароль FRN…",
            command=lambda: self.ui.request(self.ui.request_account),
        )
        self.request_password.pack(side="right")
        self._field_row(
            account,
            1,
            (
                ("callsign", "Позывной или имя", 3),
                ("email", "Логин или почта", 4),
                ("password", "Пароль", 4),
            ),
        )
        self._field_row(
            account,
            2,
            (("country", "Страна", 3), ("city", "Город", 3), ("description", "Описание", 4)),
        )
        self.manager = ttk.Checkbutton(
            account, text="Динамический пароль FRN", variable=self.dynamic
        )
        self.manager.grid(row=3, column=0, sticky="w", pady=(10, 0))
        self.remember_button = ttk.Checkbutton(
            account,
            text="Запомнить пароль в Windows",
            variable=self.remember,
            command=self._remember_clicked,
        )
        self.remember_button.grid(row=3, column=0, sticky="e", pady=(10, 0))
        self.explanation = ttk.Label(account, style="Hint.TLabel", wraplength=620)
        self.explanation.grid(row=4, column=0, sticky="w", pady=(6, 0))
        return page

    def _check_manager(self):
        host = self.fields["host"].get().strip().strip("[]").casefold()
        try:
            local = ip_address(host).is_loopback
        except ValueError:
            local = host.rstrip(".") in ("localhost", "")
        self.manager.state(["disabled" if local else "!disabled"])
        if local and self.dynamic.get():
            self.dynamic.set(False)
        self.refresh_account()
        self.explanation.configure(
            text="Пароль получит sysman.freeradionetwork.eu без шифрования."
            if self.dynamic.get()
            else "Пароль передаётся серверу без шифрования."
        )

    def refresh_account(self):
        enabled = (
            self.ui.state == "disconnected"
            and self.dynamic.get()
            and self.manager.instate(["!disabled"])
        )
        self.profiles.set_enabled(self.ui.state == "disconnected")
        self.request_password.state(["!disabled" if enabled else "disabled"])

    def _manager_changed(self, *_):
        # The next password would go to a different service.
        self.clear_password()
        self._check_manager()

    def _endpoint_changed(self, *_):
        if self.dynamic.get():
            self.dynamic.set(False)
        else:
            self.clear_password()
            self._check_manager()

    def _directory(self):
        if self.directory and self.directory.winfo_exists():
            self.directory.lift()
            return
        self.hide_password()
        controller = self.ui.controller
        self.directory = Directory(
            self.connection,
            self.ui.scale,
            self.choose,
            favorites=self.favorites,
            toggle_favorite=self.toggle_favorite,
            reload_directory=controller.directory,
            measure=controller.measure_directory,
            cancel_measure=controller.cancel_measure,
            auto_ping=controller.settings.auto_ping,
            save_auto_ping=lambda enabled: self.ui._commit({"auto_ping": enabled}),
        )
        self.ui.request(controller.directory)

    def choose(self, item):
        for key in ("host", "port", "net"):
            if self.fields[key].get() != str(item[key]):
                self.fields[key].set(item[key])
        self._sync_favorite()

    def _paste_address(self):
        try:
            text = self.ui.root.clipboard_get()
        except tk.TclError:
            raise ValueError("Скопируйте адрес сервера в буфер обмена.") from None
        item = parse_address(text, self.fields["net"].get())
        self.choose(item)
        self.ui._show("Адрес вставлен")

    def _refresh_favorites(self, index=-1):
        self.favorite.configure(values=[_server(item) for item in self.favorites])
        if index < 0:
            self.favorite.set("")
        else:
            self.favorite.current(index)
        self.remove.state(["disabled" if index < 0 else "!disabled"])
        self.favorite.state(["!disabled" if self.favorites else "disabled"])

    def _sync_favorite(self):
        try:
            item = self._form_favorite()
        except ValueError:
            self._refresh_favorites()
        else:
            index = next(
                (i for i, f in enumerate(self.favorites) if favorite_key(f) == favorite_key(item)),
                -1,
            )
            self._refresh_favorites(index)

    def _pick(self, event):
        index = self.favorite.current()
        if index >= 0:
            self.choose(self.favorites[index])

    def _port(self):
        port = self.fields["port"].get().strip()
        if not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
            raise ValueError("Укажите порт от 1 до 65535.")
        return int(port)

    def _form_favorite(self):
        item = {
            "host": self.fields["host"].get().strip(),
            "port": self._port(),
            "net": self.fields["net"].get().strip(),
        }
        endpoint(**item)
        return item

    def toggle_favorite(self, row):
        item = {k: row[k] for k in ("host", "port", "net")}
        endpoint(**item)
        new = [f for f in self.favorites if favorite_key(f) != favorite_key(item)]
        if len(new) == len(self.favorites):
            if len(new) >= 200:
                raise ValueError("В избранном можно сохранить до 200 сетей.")
            new.append(item)
        self.ui._commit({"favorites": new})
        self.favorites = new
        self._sync_favorite()
        return new

    def add(self):
        item = self._form_favorite()
        if any(favorite_key(f) == favorite_key(item) for f in self.favorites):
            self._sync_favorite()
            self.ui._show("Сеть уже в избранном")
            return
        self.toggle_favorite(item)
        self.ui._show("Сеть добавлена в избранное")

    def _remove(self):
        index = self.favorite.current()
        if index >= 0 and self.ui.request(self.toggle_favorite, self.favorites[index]):
            self.ui._show("Сеть удалена из избранного")

    def _sound(self, parent):
        page = ttk.Frame(parent)
        page.columnconfigure(0, weight=1)
        devices = card(page, row=0)
        devices.columnconfigure(1, weight=1)
        ttk.Label(devices, text="Устройства Windows", style="Heading.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ttk.Button(devices, text="Найти устройства", command=self.refresh_devices).grid(
            row=0, column=1, sticky="e"
        )
        self.device_labels = {}
        for i, (key, title, caption) in enumerate(
            (
                ("input_device", "Микрофон", "Уровень микрофона"),
                ("output_device", "Динамики", "Громкость"),
            )
        ):
            row = 2 * i + 1
            self.device_labels[key] = ttk.Label(devices, text=title)
            self.device_labels[key].grid(row=row, column=0, sticky="w", pady=(16, 0))
            self.devices[key] = combo(devices)
            self.devices[key].grid(row=row, column=1, sticky="ew", pady=(16, 0))
            self._slider(devices, row + 1, key.replace("device", "volume"), caption)
        vox = card(page, row=1, pady=(12, 0))
        vox.columnconfigure(1, weight=1)
        ttk.Label(vox, text="Голосовое управление", style="Heading.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ttk.Checkbutton(vox, text="Включать передачу голосом (VOX)", variable=self.vox).grid(
            row=1, column=0, columnspan=2, pady=(14, 0), sticky="w"
        )
        self._slider(vox, 2, "threshold", "Порог срабатывания", low=1)
        ttk.Label(
            vox,
            style="Hint.TLabel",
            wraplength=620,
            text="При включённом VOX звуки у микрофона могут попасть в эфир без нажатия PTT.",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 0))
        gateway = card(page, row=2, pady=(12, 0))
        gateway.columnconfigure(1, weight=1)
        ttk.Label(gateway, text="Радиошлюз", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Checkbutton(gateway, text="Включить", variable=self.gateway).grid(
            row=0, column=1, sticky="e"
        )
        ttk.Label(gateway, text="Частота и канал").grid(
            row=1, column=0, sticky="w", padx=(0, 16), pady=(10, 0)
        )
        self.channel = ttk.Entry(gateway, textvariable=self.band)
        self.channel.grid(row=1, column=1, sticky="ew", pady=(10, 0))
        ttk.Label(
            gateway,
            style="Hint.TLabel",
            wraplength=620,
            text="Для станции с аппаратным VOX. Выберите вход RX и выход TX, включите VOX. Пример канала — 446.03125FM CTC131.8. После разрыва подключите шлюз вручную.",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.gateway.trace_add("write", self._gateway)
        self._gateway()
        return page

    def _gateway(self, *_):
        active = self.gateway.get()
        self.channel.state(["!disabled" if active else "disabled"])
        self.autojoin.configure(variable=self.manual if active else self.reconnect)
        self.autojoin.state(["disabled" if active else "!disabled"])
        self.device_labels["input_device"].configure(
            text="Вход станции (RX)" if active else "Микрофон"
        )
        self.device_labels["output_device"].configure(
            text="Выход станции (TX)" if active else "Динамики"
        )

    def _slider(self, parent, row, key, title, low=0):
        ttk.Label(parent, text=title).grid(
            row=row, column=0, sticky="w", padx=(0, 18), pady=(12, 0)
        )
        line = ttk.Frame(parent, style="Plain.TFrame")
        line.grid(row=row, column=1, sticky="ew", pady=(12, 0))
        value = getattr(self.ui.controller.settings, key)
        display = ttk.Label(line, text=f"{value} %", width=7, anchor="e", foreground=ACCENT)
        display.pack(side="right", padx=(12, 0))
        scale = ttk.Scale(
            line,
            from_=low,
            to=100,
            value=value,
            command=lambda x: display.configure(text=f"{round(float(x))} %"),
        )
        scale.pack(side="left", fill="x", expand=True)
        self.volumes[key] = scale

    def _set_devices(self, lists, selected):
        self.available = lists
        for key, available, current in zip(self.devices, lists, selected, strict=True):
            ids = ["", *available]
            labels = ["По умолчанию в Windows", *available]
            if current not in ids:
                ids.append(current)
                labels.append(f"Недоступно ({current})")
            self.device_ids[key] = ids
            self.devices[key].configure(values=labels)
            self.devices[key].current(ids.index(current))

    def _device_id(self, key):
        index = self.devices[key].current()
        return self.device_ids[key][index] if index >= 0 else ""

    def refresh_devices(self):
        def scan():
            devices = self.ui.controller.devices()
            self._set_devices(devices, [self._device_id(key) for key in self.devices])

        self.ui.request(scan)

    def load_connection(self, data):
        for key, var in self.fields.items():
            if key != "password":
                var.set(data[key])
        self.reconnect.set(data["reconnect"])
        self.dynamic.set(data["dynamic"])
        self.encoding.set(_ENCODINGS[data["encoding"]])
        self.gateway.set(data["gateway"])
        self.vox.set(data["vox"])
        self.band.set(data["band"])
        for key, scale in self.volumes.items():
            scale.set(data[key])
        self._set_devices(self.available, (data["input_device"], data["output_device"]))
        self._sync_favorite()

    def values(self):
        result = {k: v.get().strip() for k, v in self.fields.items() if k != "password"}
        result.update(
            port=self._port(),
            encoding=list(_ENCODINGS)[self.encoding.current()],
            reconnect=self.reconnect.get() and not self.gateway.get(),
            dynamic=self.dynamic.get(),
            favorites=list(self.favorites),
            vox=self.vox.get(),
            gateway=self.gateway.get(),
            band=self.band.get().strip(),
        )
        result.update({k: self._device_id(k) for k in self.devices})
        result.update({k: round(scale.get()) for k, scale in self.volumes.items()})
        return result
