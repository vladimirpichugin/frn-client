"""Native Tk controls and scalable graphics for FRN Client."""

from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

NAVY = "#11263c"
INK = "#172f46"
MUTED = "#576e82"
BACKGROUND = "#f2f5f8"
ACCENT = "#087762"
RX = "#4de1c1"
TX = "#ffb663"
FONT = "FrnBody"
BOLD = "FrnButton"
LOG = "FrnLog"


def icon_image(size=64):
    """Render the microphone mark at the actual display or Windows icon size."""
    image = Image.new("RGBA", (4 * size, 4 * size))
    pen = ImageDraw.Draw(image)
    k = size / 16

    def rect(*xy):
        return tuple(round(p * k) for p in xy)

    pen.rounded_rectangle(rect(0, 0, 64, 64), radius=13 * k, fill=NAVY)
    pen.rounded_rectangle(rect(23, 8, 41, 38), radius=9 * k, fill=RX)
    pen.arc(rect(16, 13, 48, 45), 0, 180, fill=RX, width=round(4 * k))
    pen.line(rect(32, 44, 32, 54), width=round(4 * k), fill=RX)
    pen.rounded_rectangle(rect(21, 52, 43, 56), radius=2 * k, fill=RX)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def eye_image(size, visible):
    """Draw a crisp eye at any scale, even without a symbol font."""
    image = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(image)
    color = ACCENT if visible else MUTED
    draw.arc((0, 20, 96, 130), 208, 332, fill=color, width=7)
    draw.arc((0, -34, 96, 76), 28, 152, fill=color, width=7)
    draw.ellipse((34, 34, 62, 62), fill=color)
    if visible:
        draw.line((16, 8, 86, 78), fill="white", width=13)
        draw.line((12, 12, 82, 82), fill=color, width=7)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def _photo(root, image):
    photo = ImageTk.PhotoImage(image, master=root)
    # Ttk's image elements live as long as the interpreter, including across windows.
    owner = root._root()
    if not hasattr(owner, "_frn_images"):
        owner._frn_images = []
    owner._frn_images.append(photo)
    return photo


def _arrow(style, root, width):
    name = f"Frn{width}.downarrow"
    if name not in style.element_names():
        image = Image.new("RGBA", (4 * width, 2 * width))
        ImageDraw.Draw(image).line(
            [(1.3 * width, 0.65 * width), (2 * width, 1.35 * width), (2.7 * width, 0.65 * width)],
            fill="#516a80",
            width=round(width / 4),
            joint="curve",
        )
        arrow = _photo(root, image.resize((width, width // 2), Image.Resampling.LANCZOS))
        style.element_create(name, "image", arrow)
    return name


def _background(style, root, role, radius, colors):
    """Nine-slice backgrounds keep the corners round without resizing text or icons."""
    name = f"Frn{role}{radius}.border"
    if name in style.element_names():
        return name

    def draw(fill, outline):
        # ttk tiles the centre for each repaint. A single-pixel tile stalls Tk on Windows.
        size = 2 * (radius + 1) + 64
        image = Image.new("RGBA", (size * 4, size * 4))
        ImageDraw.Draw(image).rounded_rectangle(
            (0, 0, image.width - 1, image.height - 1),
            radius=radius * 4,
            fill=fill,
            outline=outline,
            width=4,
        )
        return _photo(root, image.resize((size, size), Image.Resampling.LANCZOS))

    default, *states = colors
    style.element_create(
        name,
        "image",
        draw(*default),
        *((state, draw(*pair)) for state, *pair in states),
        border=radius + 1,
        padding=0,
        width=1,
        height=1,
        sticky="nsew",
    )
    return name


def configure(root, factor=1.0):
    def px(value):
        return round(value * factor)

    root.configure(background=BACKGROUND)
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    fonts = root.tk.call("font", "names")
    for name, family in ((FONT, "Segoe UI"), (BOLD, "Segoe UI Semibold"), (LOG, "Consolas")):
        command = "configure" if name in fonts else "create"
        root.tk.call("font", command, name, "-family", family, "-size", -px(14))

    style.configure(".", font=FONT, foreground=INK, background="white", focuscolor=ACCENT)
    style.configure("TFrame", background=BACKGROUND)
    style.configure("Plain.TFrame", background="white")
    style.configure("Rail.TFrame", background=NAVY)
    style.configure("TLabel", background="white", foreground=INK)
    style.configure("Title.TLabel", background=BACKGROUND, font=("Segoe UI", -px(26), "bold"))
    style.configure("Heading.TLabel", font=("Segoe UI Semibold", -px(17)))
    style.configure("Hint.TLabel", foreground=MUTED, font=("Segoe UI", -px(13)))
    style.configure(
        "Version.TLabel", foreground="#9eb4c9", background=NAVY, font=("Segoe UI", -px(13))
    )
    style.configure(
        "Brand.TLabel", foreground="white", background=NAVY, font=("Segoe UI", -px(17), "bold")
    )
    surface = _background(style, root, "Card", px(12), [("white", "#dfe6ee")])
    style.configure("Card.TFrame", background=BACKGROUND)
    style.layout("Card.TFrame", [(surface, {"sticky": "nsew"})])

    console = _background(style, root, "Console", px(12), [(NAVY, None)])
    style.configure("Console.TFrame", background=BACKGROUND)
    style.layout("Console.TFrame", [(console, {"sticky": "nsew"})])

    button = _background(
        style,
        root,
        "Button",
        px(6),
        [
            ("white", "#c9d6e0"),
            ("disabled", "#edf2f6", "#dce5eb"),
            ("pressed", "#e2ebf0", "#90adbe"),
            ("active", "#f5fafc", "#90adbe"),
            ("focus", "white", ACCENT),
        ],
    )
    primary = _background(
        style,
        root,
        "Primary",
        px(6),
        [
            (ACCENT, ACCENT),
            ("disabled", "#edf2f6", "#dce5eb"),
            ("selected", "#b44134", "#b44134"),
            ("pressed", "#045c4c", "#045c4c"),
            ("active", "#045c4c", "#045c4c"),
            ("focus", ACCENT, NAVY),
        ],
    )
    nav = _background(
        style,
        root,
        "Nav",
        px(7),
        [
            (NAVY, None),
            ("focus", "#245067", ACCENT),
            ("selected", "#245067", None),
            ("active", "#1b3851", None),
        ],
    )
    for role, element in (
        ("TButton", button),
        ("Primary.TButton", primary),
        ("Nav.TButton", nav),
        ("About.TMenubutton", nav),
    ):
        style.layout(
            role,
            [
                (
                    element,
                    {
                        "sticky": "nsew",
                        "children": [
                            (
                                "Button.padding",
                                {
                                    "sticky": "nsew",
                                    "children": [
                                        ("Button.label", {"sticky": "nsew"}),
                                    ],
                                },
                            ),
                        ],
                    },
                )
            ],
        )
    line = int(root.tk.call("font", "metrics", BOLD, "-linespace"))
    style.configure(
        "TButton",
        font=BOLD,
        width=0,
        anchor="center",
        padding=(px(14), (px(36) - line) // 2),
        background="white",
    )
    style.map("TButton", background=[], foreground=[("disabled", "#8192a3")])
    style.configure("Header.TButton", background=BACKGROUND)
    style.configure("Eye.TButton", padding=(px(8), px(7)))
    style.configure("Primary.TButton", foreground="white", background=BACKGROUND)
    style.map("Primary.TButton", foreground=[("disabled", "#8192a3")])
    for name in ("Nav.TButton", "About.TMenubutton"):
        style.configure(
            name,
            font=FONT,
            anchor="w",
            padding=(px(13), (px(44) - line) // 2),
            background=NAVY,
            foreground="#c8d7e4",
            borderwidth=0,
            relief="flat",
        )
        style.map(
            name,
            background=[],
            foreground=[("selected", "white"), ("active", "white")],
            font=[("selected", BOLD)],
        )

    field = _background(
        style,
        root,
        "Field",
        px(6),
        [
            ("white", "#c9d6e0"),
            ("disabled", "#edf2f6", "#dce5eb"),
            ("focus", "white", ACCENT),
            ("active", "#f5fafc", "#90adbe"),
        ],
    )
    for name in ("Combobox", "Entry"):
        children = [
            (
                f"{name}.padding",
                {
                    "sticky": "nswe",
                    "children": [
                        (f"{name}.textarea", {"sticky": "nswe"}),
                    ],
                },
            )
        ]
        if name == "Combobox":
            children.insert(0, (_arrow(style, root, px(26)), {"side": "right", "sticky": ""}))
        style.layout("T" + name, [(field, {"sticky": "nswe", "children": children})])
        style.configure(
            "T" + name,
            padding=(px(10), (px(36) - line) // 2),
            fieldbackground="white",
            background="white",
            bordercolor="#c9d6e0",
            arrowsize=px(16),
            arrowcolor=MUTED,
        )
        style.map(
            "T" + name,
            background=[],
            fieldbackground=[("disabled", "#edf2f6"), ("readonly", "white")],
            foreground=[("disabled", "#8192a3")],
            selectbackground=[("readonly", "white")],
            selectforeground=[("readonly", INK)],
        )
    root.option_add("*TCombobox*Listbox.font", FONT)
    root.option_add("*TEntry.font", FONT)
    root.option_add("*TCombobox.font", FONT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, indicatorsize=px(14), indicatormargin=(0, 0, px(5), 0))
        style.map(name, background=[("active", "white")], foreground=[("disabled", "#8192a3")])
    style.configure(
        "Treeview",
        background="white",
        fieldbackground="white",
        rowheight=px(33),
        borderwidth=0,
        relief="flat",
        font=FONT,
        foreground=INK,
    )
    style.map("Treeview", background=[("selected", "#deedf6")], foreground=[("selected", INK)])
    style.configure("Treeview.Heading", font=BOLD, background=BACKGROUND, foreground=INK)
    style.configure(
        "PTT.Primary.TButton",
        font=("Segoe UI Semibold", -px(18)),
        padding=(px(16), px(12)),
        background=NAVY,
    )
    style.layout(
        "Actions.TMenubutton",
        [
            (
                button,
                {
                    "sticky": "nsew",
                    "children": [
                        (_arrow(style, root, px(26)), {"side": "right", "sticky": ""}),
                        (
                            "Button.padding",
                            {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]},
                        ),
                    ],
                },
            )
        ],
    )
    style.configure(
        "Actions.TMenubutton", font=BOLD, padding=(px(12), (px(36) - line) // 2), background="white"
    )
    style.map("Actions.TMenubutton", foreground=[("disabled", "#8192a3")])
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
    style.layout(
        "Vertical.TScrollbar",
        [
            (
                "Vertical.Scrollbar.trough",
                {
                    "sticky": "ns",
                    "children": [("Vertical.Scrollbar.thumb", {"sticky": "nswe", "expand": True})],
                },
            )
        ],
    )
    style.configure(
        "Vertical.TScrollbar",
        background="#c5d4df",
        bordercolor="white",
        lightcolor="white",
        darkcolor="white",
        troughcolor="white",
        arrowsize=px(10),
        borderwidth=0,
    )
    style.configure(
        "Horizontal.TScale",
        background="white",
        troughcolor="#dce5eb",
        sliderlength=px(24),
        sliderthickness=px(14),
    )


def card(parent, **grid):
    frame = ttk.Frame(parent, style="Card.TFrame", padding=(18, 12))
    frame.grid(column=0, sticky="nsew", **grid)
    return frame
