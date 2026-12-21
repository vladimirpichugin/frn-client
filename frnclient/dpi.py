"""Use physical pixels in Tk and keep the window inside the monitor work area."""

import ctypes
import sys
from ctypes import wintypes
from tkinter import ttk

_user32 = ctypes.windll.user32
_user32.MonitorFromWindow.restype = wintypes.HMONITOR


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("monitor", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    ]


def enable_dpi_awareness():
    """The packaged app has a manifest. Set the same mode before Tk in python.exe."""
    if getattr(sys, "frozen", False):
        return
    set_context = getattr(_user32, "SetProcessDpiAwarenessContext", None)
    if set_context and set_context(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
        return
    _user32.SetProcessDPIAware()


def window_dpi(root):
    get_dpi = getattr(_user32, "GetDpiForWindow", None)
    if get_dpi:
        dpi = get_dpi(wintypes.HWND(root.winfo_id()))
        if dpi:
            return dpi
    return round(root.winfo_fpixels("1i"))


def available_size(root, dpi):
    monitor = _user32.MonitorFromWindow(wintypes.HWND(root.winfo_id()), 2)
    info = _MonitorInfo()
    info.size = ctypes.sizeof(info)
    if _user32.GetMonitorInfoW(wintypes.HMONITOR(monitor), ctypes.byref(info)):
        width = info.work.right - info.work.left
        height = info.work.bottom - info.work.top
    else:
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
    # Reserve the non-client area of a resizable window with a title bar.
    rect = wintypes.RECT(0, 0, width, height)
    adjust = getattr(_user32, "AdjustWindowRectExForDpi", None)
    if adjust:
        adjust(ctypes.byref(rect), 0x00CF0000, False, 0, dpi)  # WS_OVERLAPPEDWINDOW
    else:
        _user32.AdjustWindowRectEx(ctypes.byref(rect), 0x00CF0000, False, 0)
    return 2 * width - (rect.right - rect.left), 2 * height - (rect.bottom - rect.top)


def window_dimensions(dpi, available, logical_size=(1100, 770)):
    width, height = available
    factor = min(dpi / 96, width / 954, height / 688)
    minimum = round(954 * factor), round(688 * factor)
    size = tuple(
        min(limit, max(low, round(value * factor)))
        for value, low, limit in zip(logical_size, minimum, available, strict=True)
    )
    return factor, minimum, size


def layout_metrics(parent):
    """Remember authored distances once, so changing screens never compounds rounding."""
    for widget in parent.winfo_children():
        manager = widget.winfo_manager()
        if manager in ("grid", "pack"):
            info = getattr(widget, manager + "_info")()
            setter = getattr(widget, manager + "_configure")
            for name in ("padx", "pady"):
                value = info[name]
                if value:
                    yield setter, name, value if isinstance(value, tuple) else (value,)
        if isinstance(widget, ttk.Frame):
            padding = widget.cget("padding")
            if padding:
                yield widget.configure, "padding", tuple(int(str(x)) for x in padding)
        if isinstance(widget, ttk.Label) and widget.cget("wraplength"):
            yield widget.configure, "wraplength", (int(str(widget.cget("wraplength"))),)
        yield from layout_metrics(widget)
