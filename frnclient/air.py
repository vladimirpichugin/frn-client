"""Live room, hold-to-talk controls, participants, and public or private messages."""

import math
import tkinter as tk
from collections import Counter
from datetime import datetime
from tkinter import messagebox, ttk

from .controls import combo
from .settings import format_address
from .style import ACCENT, BOLD, FONT, INK, MUTED, NAVY, RX, TX, card

_STATUS = ("Доступен", "Только слушаю", "Отсутствую")
_USER_STATUS = ("Доступен", "Слушает", "Отошёл")
_STATES = {
    "disconnected": "Нет соединения",
    "connecting": "Подключение…",
    "retrying": "Переподключение…",
    "connected": "В сети",
}


class Levels(tk.Canvas):
    """Two 60 dB scales from normalized audio levels."""

    def __init__(self, parent):
        super().__init__(parent, background=NAVY, highlightthickness=0, width=2, height=62)
        self.factor = 1
        self.levels = (0, 0)
        self.lit = [0, 0]
        self.bind("<Configure>", self._layout)

    def set_scale(self, factor):
        self.factor = factor
        self.configure(height=round(62 * factor))
        self._layout()

    def _layout(self, event=None):
        self.delete("all")
        self.lit = [0, 0]
        f = self.factor
        width = self.winfo_width()
        start = 40 * f
        end = width - 94 * f
        if start >= end:
            return
        stride = (end - start) / 40
        for line, name, color in ((0, "RX", RX), (1, "TX", TX)):
            y = round((15 + 32 * line) * f)
            self.create_text(0, y, text=name, fill=color, anchor="w", font=BOLD)
            for i in range(40):
                x = start + i * stride
                self.create_rectangle(
                    round(x),
                    round(y - 7 * f),
                    round(x + 0.72 * stride),
                    round(y + 7 * f),
                    fill="#36526b",
                    outline="",
                    tags=f"bar{line}_{i}",
                )
            self.create_text(width - 1, y, font=FONT, anchor="e", fill="white", tags=f"value{line}")
        self.update_levels(*self.levels)

    def update_levels(self, rx, tx):
        self.levels = rx, tx
        for line, value in enumerate(self.levels):
            db = 20 * math.log10(min(value, 1)) if value > 0 else -math.inf
            count = round(max(0, 1 + db / 60) * 40)
            old, self.lit[line] = self.lit[line], count
            for i in range(min(old, count), max(old, count)):
                color = (RX, TX)[line] if count > old else "#36526b"
                self.itemconfigure(f"bar{line}_{i}", fill=color)
            number = str(round(db)).replace("-", "−") if math.isfinite(db) else "−∞"
            self.itemconfigure(f"value{line}", text=f"{number} dBFS")


class Air(ttk.Frame):
    def __init__(self, parent, ui):
        super().__init__(parent)
        self.ui = ui
        self.controller = ui.controller
        self.users = {}
        self.blocked = []
        self.user_id = ""
        self.role = ""
        self.speaker = ""
        self.held = ""
        self.transmitting = False
        self.online = False
        self.room = ""
        self.recipients = [""]
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self._connection()
        self._radio()
        columns = ttk.Frame(self)
        columns.grid(row=2, column=0, sticky="nsew")
        columns.columnconfigure(0, weight=4, uniform="room")
        columns.columnconfigure(1, weight=6, uniform="room")
        columns.rowconfigure(0, weight=1)
        self._participants(columns)
        self._chat(columns)
        self.set_state("disconnected")
        self.server.configure(text=self.endpoint())

    def endpoint(self):
        value = self.controller.settings
        return format_address(value.host, value.port)

    def _connection(self):
        frame = card(self, row=0)
        frame.columnconfigure(0, weight=2, uniform="controls")
        frame.columnconfigure(1, weight=2, uniform="controls")
        frame.columnconfigure(2, weight=2, uniform="controls")
        self.connection = ttk.Label(frame, style="Heading.TLabel", width=1)
        self.connection.grid(row=0, column=0, sticky="ew")
        self.server = ttk.Label(frame, style="Hint.TLabel", width=1)
        self.server.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        ttk.Label(frame, text="Сеть", style="Hint.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(frame, text="Мой статус", style="Hint.TLabel").grid(row=0, column=2, sticky="w")
        self.net = combo(frame)
        self.net.grid(row=1, column=1, sticky="ew", padx=(0, 12))
        self.net.bind("<<ComboboxSelected>>", self._switch)
        self.status = combo(frame, values=_STATUS)
        self.status.current(0)
        self.status.grid(row=1, column=2, sticky="ew")
        self.status.bind("<<ComboboxSelected>>", self._status)

    def _radio(self):
        panel = ttk.Frame(self, padding=(18, 14), style="Console.TFrame")
        panel.grid(row=1, column=0, sticky="ew", pady=12)
        panel.columnconfigure(1, weight=1)
        self.ptt = ttk.Button(panel, text="Говорить (PTT)", style="PTT.Primary.TButton")
        self.ptt.grid(row=0, column=0, sticky="ew")
        self.hint = ttk.Label(
            panel,
            text="Удерживайте кнопку или пробел",
            style="Hint.TLabel",
            background=NAVY,
            foreground="#c5dae8",
        )
        self.hint.grid(row=1, column=0, pady=(6, 0))
        self.levels = Levels(panel)
        self.levels.grid(row=0, column=1, rowspan=2, sticky="ew", padx=(28, 0))
        self.ptt.bind("<ButtonPress-1>", lambda e: self.press("mouse"))
        self.ptt.bind("<ButtonRelease-1>", lambda e: self.release("mouse"))
        self.ptt.bind("<Leave>", lambda e: self.release("mouse"))
        self.ptt.bind("<KeyPress-space>", self._space)
        self.ui.root.bind("<KeyPress-space>", self._space)
        self.ui.root.bind("<KeyRelease-space>", lambda e: self.release("space"))
        self.ui.root.bind("<FocusOut>", self._focus_out)
        self.ui.root.bind("<Escape>", lambda e: self.release())
        self.bind("<Unmap>", lambda e: self.release())

    def _focus_out(self, event):
        # Tk sends FocusOut to the toplevel when a click moves focus to PTT.
        if (
            self.held == "mouse"
            and event.widget is self.ui.root
            and str(self.tk.call("focus")) == str(self.ptt)
        ):
            return
        if self.held == "space" or event.widget in (self.ui.root, self.ptt):
            self.release()

    def _space(self, event):
        if (
            event.widget in (self.ui.root, self.ptt, self.tree, self.transcript)
            and not event.state & 0xC
        ):
            return self.press("space")

    def press(self, source):
        if self.held or self.ui.current != "Эфир" or self.ptt.instate(["disabled"]):
            return "break"
        if source == "mouse":
            self.ptt.focus_set()
        if self.ui.request(self.controller.ptt, True):
            self.held = source
            self.ptt.state(["pressed"])
            self._caption()
        return "break"

    def release(self, source=None):
        if self.held and source in (self.held, None):
            self.held = ""
            self.ptt.state(["!pressed"])
            self.ui.request(self.controller.ptt, False)
            self._caption()
        return "break"

    def _caption(self):
        text = (
            "Передача"
            if self.transmitting
            else "Запрос передачи…"
            if self.held
            else "Говорить (PTT)"
        )
        self.ptt.configure(text=text)
        self.ptt.state(["selected" if self.transmitting else "!selected"])
        self.ui.nav["Эфир"].configure(text="Эфир  ·  Передача" if self.transmitting else "Эфир")
        if self.status.current() != 0 or self.users.get(self.user_id, {}).get("muted", False):
            hint = "Передача недоступна"
        elif self.controller.settings.vox:
            hint = "Голосовое управление (VOX)"
        else:
            hint = "Удерживайте кнопку или пробел"
        self.hint.configure(text=hint)

    def _participants(self, parent):
        panel = card(parent, row=0, padx=(0, 6))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        self.count = ttk.Label(panel, text="Участники", style="Heading.TLabel")
        self.count.grid(row=0, column=0, sticky="w")
        self.tree = ttk.Treeview(
            panel, columns=("name", "status"), show="", height=2, selectmode="browse"
        )
        self.tree.grid(row=1, column=0, sticky="nsew", pady=10)
        self.tree.tag_configure("speaker", foreground=ACCENT, background="#daf7ef", font=BOLD)
        self.tree.bind("<<TreeviewSelect>>", self._selection)
        self.tree.bind("<KeyPress-space>", self._space)
        self.tree.bind("<Double-1>", self._private)
        self.tree.bind("<Return>", self._private)
        scroll = ttk.Scrollbar(panel, command=self.tree.yview)
        scroll.grid(row=1, column=1, sticky="ns", pady=10)
        self.tree.configure(yscrollcommand=scroll.set)
        self.details = ttk.Label(panel, style="Hint.TLabel", width=1)
        self.details.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.actions = ttk.Menubutton(
            panel, text="Действия", direction="above", style="Actions.TMenubutton"
        )
        self.menu = tk.Menu(self.actions, tearoff=False)
        self.unblock_menu = tk.Menu(self.actions, tearoff=False)
        self.actions.configure(menu=self.menu)
        self.actions.grid(row=3, column=0, columnspan=2, sticky="ew")

    def set_scale(self, factor):
        self.tree.column(
            "status",
            width=round(93 * factor),
            minwidth=round(86 * factor),
            stretch=False,
            anchor="e",
        )
        self.tree.column("name", width=round(80 * factor), minwidth=round(32 * factor))
        self.levels.set_scale(factor)

    def _selection(self, event=None):
        selected = self.tree.selection()
        uid = selected[0] if selected else ""
        user = self.users.get(uid)
        self.menu.delete(0, "end")
        if not user:
            self.details.configure(text="")
        else:
            info = [user[k] for k in ("city", "country", "description") if user.get(k)]
            band = user.get("band", "")
            if band:
                info.append("Клиент ПК" if band.casefold() == "pc only" else band)
            self.details.configure(text=", ".join(info))
        allowed = bool(user and uid and uid != self.user_id)
        admin = self.role in ("OWNER", "NETOWNER", "ADMIN")
        show_blocks = bool(admin and self.blocked)
        self.actions.state(["!disabled" if allowed or show_blocks else "disabled"])
        if show_blocks and not allowed:
            self.actions.configure(menu=self.unblock_menu, text=f"Блокировки ({len(self.blocked)})")
            return
        self.actions.configure(menu=self.menu, text="Действия")
        self.menu.add_command(label="Личное сообщение", command=self._private)
        if allowed and admin:
            self.menu.add_separator()
            mute = (
                ("unmute", "Разрешить передачу")
                if user["muted"]
                else ("mute", "Запретить передачу")
            )
            for action, label in (mute, ("kick", "Отключить"), ("block", "Заблокировать")):
                self.menu.add_command(
                    label=label,
                    command=lambda a=action, title=label, u=uid: self._moderate(a, title, u),
                )

            if show_blocks:
                self.menu.add_separator()
                self.menu.add_cascade(label="Снять блокировку", menu=self.unblock_menu)

    def set_blocked(self, users):
        self.blocked = list(dict.fromkeys(uid for uid in users if uid and uid != self.user_id))
        self.unblock_menu.delete(0, "end")
        for uid in self.blocked:
            self.unblock_menu.add_command(
                label=f"Снять блокировку ID {uid}", command=lambda u=uid: self._unblock(u)
            )
        self._selection()

    def _unblock(self, uid):
        if self.role not in ("OWNER", "NETOWNER", "ADMIN") or uid not in self.blocked:
            return
        if messagebox.askyesno(
            "Блокировки", f"Снять блокировку пользователя с ID «{uid}»?", parent=self, default="no"
        ):
            if uid in self.blocked:
                self.ui.request(self.controller.moderate, "unblock", uid)

    def _moderate(self, action, label, uid):
        if uid not in self.users:
            return
        who = "участнику" if action in ("mute", "unmute") else "участника"
        if messagebox.askyesno(
            "Участники", f"{label} {who} «{self.users[uid]['name']}»?", parent=self, default="no"
        ):
            if uid in self.users:
                self.ui.request(self.controller.moderate, action, uid)

    def _private(self, event=None):
        selected = self.tree.selection()
        if selected and selected[0] in self.recipients[1:]:
            self.target.current(self.recipients.index(selected[0]))
            self.entry.focus_set()

    def _chat(self, parent):
        panel = ttk.Frame(parent, style="Card.TFrame", padding=(18, 12))
        panel.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        header = ttk.Frame(panel, style="Plain.TFrame")
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(header, text="Чат", style="Heading.TLabel").pack(side="left", padx=(0, 18))
        self.target = combo(header)
        self.target.pack(side="left", fill="x", expand=True)
        self.transcript = tk.Text(
            panel,
            state="disabled",
            width=1,
            height=2,
            font=FONT,
            background="white",
            foreground=INK,
            wrap="word",
            borderwidth=0,
            highlightthickness=0,
        )
        self.transcript.grid(row=1, column=0, sticky="nsew", pady=10)
        self.transcript.tag_configure("name", foreground=ACCENT, font=BOLD)
        self.transcript.tag_configure("private", foreground="#77409a", font=BOLD)
        self.transcript.tag_configure("time", foreground=MUTED)
        scroll = ttk.Scrollbar(panel, command=self.transcript.yview)
        scroll.grid(row=1, column=1, sticky="ns", pady=10)
        self.transcript.configure(yscrollcommand=scroll.set)
        line = ttk.Frame(panel, style="Plain.TFrame")
        line.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.send = ttk.Button(line, text="Отправить", command=self._send)
        self.send.pack(side="right", padx=(8, 0))
        self.draft = tk.StringVar(self)
        self.entry = ttk.Entry(line, width=1, textvariable=self.draft)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", self._send)
        self.transcript.bind("<KeyPress-space>", self._space)

    def _send(self, event=None):
        message = self.entry.get().strip()
        index = self.target.current()
        if self.online and message and 0 <= index < len(self.recipients):
            if self.ui.request(self.controller.send_text, message, self.recipients[index]):
                self.draft.set("")
        return "break"

    def append(self, sender, text, private=False):
        box = self.transcript
        follow = box.yview()[1] >= 1 or box.index("end-1c") == "1.0"
        box.configure(state="normal")
        box.insert("end", f"{datetime.now():%H:%M}  ", "time")
        if sender:
            name = f"Лично · {sender}" if private else sender
            box.insert("end", f"{name}  ", "private" if private else "name")
        box.insert("end", text + "\n", ())
        if int(box.index("end").split(".")[0]) > 500:
            box.delete("1.0", "end-500l")
        box.configure(state="disabled")
        if follow:
            box.see("end")

    def _status(self, event):
        self.release()
        if not self.ui.request(self.controller.set_status, self.status.current()):
            self.status.current(self.current_status)
        self.current_status = self.status.current()
        self._enable_ptt()

    def _enable_ptt(self):
        # A successful login can arrive before the first station list and its mute flag.
        muted = self.users.get(self.user_id, {}).get("muted", bool(self.user_id))
        self.ptt.state(
            [
                "!disabled"
                if self.online and self.status.current() == 0 and not muted
                else "disabled"
            ]
        )
        self._caption()

    def _switch(self, event):
        self.release()
        net = self.net.get()
        if net == self.room:
            return
        if (
            not self.ui.confirm_gateway(net)
            or not self.online
            or not self.ui.request(self.controller.switch_net, net)
        ):
            self.net.set(self.room)

    def set_state(self, state):
        self.online = state == "connected"
        title = (
            "Радиошлюз в сети"
            if self.online and self.controller.settings.gateway
            else _STATES[state]
        )
        self.connection.configure(text=title, foreground=ACCENT if self.online else INK)
        if not self.online:
            self.release()
            self.current_status = 0
            self.status.current(0)
            self.speaker = self.user_id = self.role = ""
            self.transmitting = False
            self.levels.update_levels(0, 0)
            self.net.configure(values=())
            self.net.set(self.controller.settings.net)
            self.set_clients([])
            self.set_blocked([])
            self.draft.set("")
        for control in (self.net, self.status, self.entry, self.send, self.target):
            control.state(["!disabled" if self.online else "disabled"])
        self._enable_ptt()

    def set_clients(self, users):
        old = self.tree.selection()
        index = self.target.current()
        target = self.recipients[index] if index > 0 else ""
        self.users = {u["id"]: u for u in users if u["id"]}
        self.tree.delete(*self.tree.get_children())
        self.count.configure(text=f"Участники ({len(self.users)})" if self.online else "Участники")
        for uid in self.users:
            self.tree.insert("", "end", iid=uid)
            self._show_user(uid)
        if old and old[0] in self.users:
            self.tree.selection_set(old[0])
        self._selection()
        self.recipients = [""] + [uid for uid in self.users if uid != self.user_id]
        names = Counter(user["name"] for user in self.users.values())
        labels = ["Общий чат"]
        for uid in self.recipients[1:]:
            name = self.users[uid]["name"]
            labels.append(f"Лично — {name} ({uid})" if names[name] > 1 else f"Лично — {name}")
        self.target.configure(values=labels)
        if target and target not in self.recipients:
            # Never reroute a private draft to the room if its recipient leaves.
            self.draft.set("")
            target = ""
        self.target.current(self.recipients.index(target))
        if self.users.get(self.user_id, {}).get("muted", False):
            self.release()
        self._enable_ptt()

    def _show_user(self, uid):
        if uid not in self.users:
            return
        user = self.users[uid]
        active = uid == self.speaker
        status = (
            "Говорит" if active else "Без TX" if user["muted"] else _USER_STATUS[user["status"]]
        )
        self.tree.item(uid, values=(user["name"], status), tags=("speaker",) if active else ())

    def on_event(self, event, data):
        if event == "session":
            self.role = data["role"]
            self.user_id = data.get("id", "")
            self._enable_ptt()
            self.room = data["net"]
            self.net.set(self.room)
            self.draft.set("")
            self.transcript.configure(state="normal")
            self.transcript.delete("1.0", "end")
            self.transcript.configure(state="disabled")
            if data["motd"]:
                self.append("Сервер", data["motd"])
        elif event == "nets":
            self.net.configure(values=data)
        elif event == "blocked":
            self.set_blocked(data)
        elif event == "identity":
            self.user_id = data
        elif event == "clients":
            self.set_clients(data)
        elif event == "status":
            self.current_status = data
            self.status.current(data)
            if data:
                self.release()
            self._enable_ptt()
        elif event == "speaker":
            old, self.speaker = self.speaker, data
            self._show_user(old)
            self._show_user(self.speaker)
        elif event == "tx":
            self.transmitting = data
            if not data:
                self.held = ""
                self.ptt.state(["!pressed"])
            self._caption()
        elif event == "level":
            self.levels.update_levels(*data)
        elif event == "chat":
            self.append(data["sender"], data["text"], data["private"])
