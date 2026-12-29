"""Windows hotkey polling and non-activating Tk overlay."""
import ctypes
import time
import tkinter as tk
from PIL import ImageTk

from .hud import KEY, TRACK, message_panel, reading_panel

user = ctypes.windll.user32
user.GetForegroundWindow.restype = ctypes.c_void_p
user.GetWindowTextW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int)
user.GetAsyncKeyState.restype = ctypes.c_short
user.GetParent.argtypes = (ctypes.c_void_p,)
user.GetParent.restype = ctypes.c_void_p


def init_dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user.SetProcessDPIAware()


def screen_size():
    return user.GetSystemMetrics(0), user.GetSystemMetrics(1)


def in_game():
    text = ctypes.create_unicode_buffer(256)
    user.GetWindowTextW(user.GetForegroundWindow(), text, len(text))
    return text.value.lower().startswith("war thunder")


class Hotkeys:
    def __init__(self, settings):
        self.bindings = settings.bindings()
        self.codes = set().union(*self.bindings)
        self.held = set()

    def poll(self):
        down = {code for code in self.codes if user.GetAsyncKeyState(code) & 0x8000}
        pressed = {keys for keys in self.bindings if keys <= down}
        new = pressed - self.held
        self.held = pressed
        return [self.bindings[keys] for keys in new]


class Overlay:
    def __init__(self, root):
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-disabled", True)
        self.window.configure(bg=KEY)
        self.window.attributes("-transparentcolor", KEY)
        self.canvas = tk.Canvas(self.window, highlightthickness=0, borderwidth=0, bg=KEY)
        self.canvas.pack()
        self.timer = None

    def hide(self):
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer = None
        self.window.withdraw()

    def show(self, content, settings):
        self.hide()
        win = self.window
        w, h = screen_size()
        zoom = min(2, max(1, h/1200))
        if isinstance(content, str):
            image, color = message_panel(content, zoom)
        else:
            image, color = reading_panel(content, settings, zoom)
        width, height = image.size
        self.canvas.delete("all")
        self.canvas.configure(width=width, height=height)
        self.photo = ImageTk.PhotoImage(image, master=win)
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        pad, y0 = round(16*zoom), height-round(10*zoom)
        self.line = (pad, y0, width-2*pad)
        for fill, tag in ((TRACK, "track"), (color, "time")):
            self.canvas.create_line(pad, y0, width-pad, y0, fill=fill, tags=tag,
                                    width=max(2, round(2.4*zoom)), capstyle="round")
        x = max(0, min(settings.left, w-width))
        y = max(0, min(settings.top, h-height))
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.attributes("-alpha", .91 if settings.transparent else 1.0)
        win.update_idletasks()
        hwnd = ctypes.c_void_p(user.GetParent(win.winfo_id()))
        # GWL_EXSTYLE: preserve Tk flags, add layered, click-through and no-activate.
        flags = user.GetWindowLongW(hwnd, -20)
        user.SetWindowLongW(hwnd, -20, flags | 0x80000 | 0x20 | 0x08000000)
        win.deiconify()
        self.duration = settings.duration
        self.deadline = time.monotonic() + self.duration
        self._tick()

    def _tick(self):
        self.timer = None
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            self.hide()
            return
        left, y, width = self.line
        self.canvas.coords("time", left, y, left + width*remaining/self.duration, y)
        # A monotonic deadline avoids stretching the countdown under CPU load.
        delay = min(50, max(1, round(remaining*1000)))
        self.timer = self.window.after(delay, self._tick)
