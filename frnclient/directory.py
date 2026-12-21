"""Browse FRN networks without changing the connection until a network is chosen."""

import tkinter as tk
from tkinter import ttk

from .catalog import UNKNOWN, country_name, endpoint_key, grouped
from .dpi import available_size, window_dpi
from .settings import favorite_key, format_address
from .style import ACCENT, BACKGROUND, BOLD, INK, MUTED


def _ping(row):
    if "latency_ms" not in row:
        return "—"
    value = row["latency_ms"]
    return "Нет ответа" if value is None else f"{value:.0f} мс"


class Directory(tk.Toplevel):
    def __init__(
        self,
        parent,
        scale,
        choose,
        *,
        favorites,
        toggle_favorite,
        reload_directory,
        measure,
        cancel_measure,
        auto_ping,
        save_auto_ping,
    ):
        super().__init__(parent)
        self.withdraw()
        self.title("Каталог серверов FRN")
        self.configure(background=BACKGROUND)
        owner = parent.winfo_toplevel()
        self.transient(owner)
        self.choose = choose
        self.favorites = list(favorites)
        self.toggle_favorite = toggle_favorite
        self.reload_directory = reload_directory
        self.measure = measure
        self.cancel_measure = cancel_measure
        self.auto_ping = tk.BooleanVar(self, auto_ping)
        self.save_auto_ping = save_auto_ping
        self._catalog = {}
        self._items = {}
        self._visible = []
        self._collapsed = set()
        self._loading = True
        self._measuring = False
        self._pending = set()
        self._error = ""
        self.search = tk.StringVar(self)
        self.favorites_only = tk.BooleanVar(self)

        def px(n):
            return round(n * scale)

        width, height = available_size(owner, window_dpi(owner))
        self.geometry(f"{min(px(880), width)}x{min(px(584), height)}")
        self.minsize(min(px(638), width), min(px(344), height))
        panel = ttk.Frame(self, style="Card.TFrame", padding=px(16))
        panel.pack(fill="both", expand=True, padx=px(12), pady=px(12))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        self._toolbar(panel, px)
        self._table(panel, px)
        self._footer(panel, px)
        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<F5>", lambda event: self.reload_button.invoke())
        self.bind("<Control-f>", self._focus_search)
        self.search.trace_add("write", self.refresh)
        self.favorites_only.trace_add("write", self.refresh)
        self.refresh()
        self.deiconify()
        self.grab_set()
        self.entry.focus_set()

    def _toolbar(self, panel, px):
        bar = ttk.Frame(panel, style="Plain.TFrame")
        bar.grid(row=0, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)
        ttk.Label(bar, text="Поиск").grid(row=0, column=0, padx=(0, px(8)))
        self.entry = ttk.Entry(bar, textvariable=self.search, width=1)
        self.entry.grid(row=0, column=1, sticky="ew")
        ttk.Checkbutton(bar, text="Только избранное", variable=self.favorites_only).grid(
            row=0, column=2, padx=px(12)
        )
        self.measure_button = ttk.Button(bar, text="Измерить пинг", command=self._measure)
        self.measure_button.grid(row=0, column=3, padx=(0, px(8)))
        self.reload_button = ttk.Button(bar, text="Обновить", command=self._reload)
        self.reload_button.grid(row=0, column=4)
        details = ttk.Frame(panel, style="Plain.TFrame")
        details.grid(row=1, column=0, sticky="ew", pady=(px(12), px(8)))
        self.auto_button = ttk.Checkbutton(
            details,
            text="Пинг TCP при открытии",
            variable=self.auto_ping,
            command=self._auto_changed,
        )
        self.auto_button.pack(side="left")
        self.summary = ttk.Label(details, font=BOLD, foreground=ACCENT)
        self.summary.pack(side="right")
        ttk.Label(
            details,
            text="Страна по домену или участникам",
            style="Hint.TLabel",
            wraplength=px(254),
            justify="center",
        ).pack(expand=True)

    def _table(self, panel, px):
        body = ttk.Frame(panel, style="Plain.TFrame")
        body.grid(row=2, column=0, sticky="nsew")
        style = ttk.Style(self)
        style.configure(
            "Directory.Treeview.Heading", borderwidth=0, relief="flat", padding=(px(6), px(6))
        )
        self.tree = ttk.Treeview(
            body,
            columns=("server", "count", "ping", "star"),
            selectmode="browse",
            height=2,
            style="Directory.Treeview",
        )
        # Start at the minimum widths. Tk only stretches columns on the first layout.
        for key, title, minimum, anchor in (
            ("#0", "Страна и сеть", 145, "w"),
            ("server", "Адрес и порт", 128, "w"),
            ("count", "Участники", 106, "center"),
            ("ping", "Пинг", 100, "center"),
            ("star", "★", 48, "center"),
        ):
            self.tree.heading(key, text=title, anchor=anchor)
            self.tree.column(
                key, width=px(minimum), minwidth=px(minimum), stretch=anchor == "w", anchor=anchor
            )
        self.tree.tag_configure("country", background="#e8f2f5", foreground=INK, font=BOLD)
        self.tree.tag_configure("saved", foreground=ACCENT)
        self.tree.tag_configure("absent", foreground=MUTED)
        scroll = ttk.Scrollbar(body, command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(fill="both", expand=True)
        self.empty = ttk.Label(body, foreground=MUTED, justify="center", wraplength=px(420))
        self.tree.bind("<<TreeviewSelect>>", self._selection)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<Double-1>", self._double)
        self.tree.bind("<Return>", self.select)
        self.tree.bind("<space>", self._toggle)

    def _footer(self, panel, px):
        bar = ttk.Frame(panel, style="Plain.TFrame")
        bar.grid(row=3, column=0, sticky="ew", pady=(px(12), 0))
        bar.columnconfigure(0, weight=1)
        self.info = ttk.Label(bar, width=1, style="Hint.TLabel", wraplength=px(280))
        self.info.grid(row=0, column=0, sticky="ew")
        self.favorite_button = ttk.Button(bar, text="В избранное", command=self._toggle)
        self.favorite_button.grid(row=0, column=1, padx=px(10))
        self.select_button = ttk.Button(
            bar, text="Выбрать", command=self.select, style="Primary.TButton"
        )
        self.select_button.grid(row=0, column=2)

    def _focus_search(self, event):
        self.entry.focus_set()
        self.entry.selection_range(0, "end")
        return "break"

    def populate(self, rows):
        self._loading = False
        self._error = ""
        self._catalog = {favorite_key(row): dict(row) for row in rows}
        self.refresh()
        if self.auto_ping.get() and self._visible and not self._measuring:
            self._measure()

    def _auto_changed(self):
        enabled = self.auto_ping.get()
        try:
            self.save_auto_ping(enabled)
        except (ValueError, OSError, RuntimeError) as exc:
            self.auto_ping.set(not enabled)
            self._error = str(exc)
            self._status()
            return
        self._error = ""
        if enabled and self._visible and not self._loading and not self._measuring:
            self._measure()
        elif not enabled:
            self._stop_measure()
            self.refresh()

    def _reload(self):
        self._stop_measure()
        self._loading = True
        self._error = ""
        self.refresh()
        try:
            self.reload_directory()
        except (ValueError, OSError, RuntimeError) as exc:
            self.error(str(exc))

    def error(self, message):
        self._loading = False
        self._stop_measure()
        self._error = message
        self.refresh()

    def _measure(self):
        if self._measuring:
            self._stop_measure()
            self.refresh()
            return
        self._error = ""
        self._pending = {endpoint_key(row) for row in self._visible}
        self._measuring = True
        self._status()
        try:
            self.measure(self._visible)
        except (ValueError, OSError, RuntimeError) as exc:
            self.error(str(exc))

    def _stop_measure(self):
        if self._measuring:
            self._measuring = False
            self.cancel_measure()

    def latency(self, data):
        # A final empty batch ends the run. Reorder only once, after all results arrive.
        if not data:
            self._measuring = False
            self.refresh()
            return
        self._pending.difference_update(data)
        for row in self._catalog.values():
            key = endpoint_key(row)
            if key in data:
                row["latency_ms"] = data[key]
        if not self._measuring:
            self.refresh()
            return
        for iid, row in self._items.items():
            if "count" in row and endpoint_key(row) in data:
                self.tree.set(iid, "ping", _ping(row))
        self._status()

    def _filtered(self):
        source = self._saved if self.favorites_only.get() else self._catalog
        query = self.search.get().strip().casefold()
        self._visible = []
        absent = []
        for key, item in source.items():
            row = self._catalog.get(key, item)
            address = format_address(row["host"], row["port"])
            if query and query not in f"{country_name(row)} {address} / {row['net']}".casefold():
                continue
            if key in self._catalog:
                self._visible.append(row)
            else:
                absent.append(row)
        total = len(self._visible) + len(absent)
        self.summary.configure(text=f"Сетей: {total} из {len(source)}")
        groups = grouped(self._visible)
        if absent:
            groups.append(("Нет в каталоге", absent))
        return groups

    def refresh(self, *filter_change):
        tree = self.tree
        selected = tree.selection()
        was_visible = selected and tree.bbox(selected[0])
        position = tree.yview()[0]
        for group in tree.get_children():
            if group not in self._items:
                if tree.item(group, "open"):
                    self._collapsed.discard(group)
                else:
                    self._collapsed.add(group)
        tree.delete(*tree.get_children())
        self._items.clear()
        self._saved = {favorite_key(row): row for row in self.favorites}
        groups = self._filtered()
        for country, rows in groups:
            parent = ""
            if len(groups) > 1 or len(rows) > 1 or country != UNKNOWN:
                parent = tree.insert(
                    "",
                    "end",
                    iid=country,
                    text=f"{country}   ·   {len(rows)}",
                    tags=("country",),
                    open=country not in self._collapsed,
                )
            for row in rows:
                key = favorite_key(row)
                iid = f"network:{key[0]}:{key[1]}/{key[2]}"
                self._items[iid] = row
                address = format_address(row["host"], row["port"])
                star = "★" if key in self._saved else "☆"
                tag = "saved" if key in self._saved else "regular"
                tree.insert(
                    parent,
                    "end",
                    iid=iid,
                    text=row["net"],
                    values=(address, row.get("count", "—"), _ping(row), star),
                    tags=(tag if "count" in row else "absent",),
                )
        if groups:
            self.empty.place_forget()
        else:
            self.empty.configure(text=self._empty_message())
            self.empty.place(relx=0.5, rely=0.55, anchor="center")
        tree.yview_moveto(0 if filter_change else position)
        if selected and tree.exists(selected[0]):
            tree.selection_set(selected)
            tree.focus(selected[0])
            parent = tree.parent(selected[0])
            if was_visible and (not parent or tree.item(parent, "open")):
                tree.see(selected[0])
        self._selection()
        self._status()

    def _empty_message(self):
        if self.favorites_only.get() and not self.favorites:
            return "В избранном пока нет сетей.\nСнимите фильтр и нажмите ☆ рядом с сетью."
        if self._loading:
            return "Загрузка каталога…"
        if self._error and not self._catalog:
            return "Не удалось загрузить каталог. Нажмите «Обновить»."
        if self.search.get().strip():
            return "Ничего не найдено. Измените запрос или снимите фильтр."
        return "Каталог пуст. Попробуйте обновить список позже."

    def _status(self):
        self.reload_button.state(["disabled" if self._loading else "!disabled"])
        self.measure_button.configure(text="Остановить" if self._measuring else "Измерить пинг")
        can_measure = self._measuring or (self._visible and not self._loading)
        self.measure_button.state(["!disabled" if can_measure else "disabled"])
        if self._error:
            text = self._error
        elif self._loading:
            text = "Загрузка каталога…"
        elif self._measuring:
            text = f"Измеряем пинг. Осталось серверов: {len(self._pending)}"
        else:
            text = "Пробел — поставить или снять звезду"
        self.info.configure(text=text, foreground="#ad3030" if self._error else MUTED)

    def _selected(self):
        selected = self.tree.selection()
        return self._items.get(selected[0]) if selected else None

    def _selection(self, event=None):
        row = self._selected()
        saved = row and favorite_key(row) in self._saved
        self.favorite_button.configure(text="Убрать из избранного" if saved else "В избранное")
        for button in (self.select_button, self.favorite_button):
            button.state(["!disabled" if row else "disabled"])

    def _click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid in self._items and self.tree.identify_column(event.x) == "#4":
            self.tree.focus_set()
            self.tree.focus(iid)
            self.tree.selection_set(iid)
            return self._toggle()

    def _double(self, event):
        iid = self.tree.identify_row(event.y)
        if iid in self._items:
            # A result batch may have moved the row between clicks.
            if self.tree.identify_column(event.x) != "#4" and self.tree.selection() == (iid,):
                self.select()
            return "break"

    def _toggle(self, event=None):
        if row := self._selected():
            try:
                self.favorites = list(self.toggle_favorite(row))
                self._error = ""
            except (ValueError, OSError) as exc:
                self._error = str(exc)
            self.refresh()
        return "break"

    def select(self, event=None):
        if row := self._selected():
            self.choose(row)
            self.destroy()
        elif selected := self.tree.selection():
            iid = selected[0]
            self.tree.item(iid, open=not self.tree.item(iid, "open"))
        return "break"

    def destroy(self):
        self._stop_measure()
        super().destroy()
