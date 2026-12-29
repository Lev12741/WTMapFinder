import math
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk

from .core import Region, auto_region, grid_spacing, calibrate
from .scale import Scale
from .hud import Display
from .terrain import Relief
from .settings import Settings, MOUSE

BG = "#101722"
PANEL = "#192432"
TEXT = "#f2f6fc"
SUB = "#adbed2"
GOLD = "#ffcf57"
TEAL = "#65e0c3"
RED = "#ff9988"


def label(parent, text, size=10, color=TEXT, bold=False, **kw):
    return tk.Label(parent, text=text, fg=color, bg=parent["bg"], anchor="w",
                    font=("Segoe UI", -size, "bold" if bold else "normal"), **kw)


def button(parent, text, command, primary=False, **kw):
    return tk.Button(parent, text=text, command=command, font=("Segoe UI", -14, "bold"),
                     bg=GOLD if primary else "#29394d", fg=BG if primary else TEXT,
                     activebackground="#ffe299" if primary else "#344c68",
                     activeforeground=BG if primary else TEXT, cursor="hand2",
                     bd=0, highlightthickness=0, padx=14, pady=8, **kw)


def field(parent, value, width=10):
    entry = tk.Entry(parent, width=width, bg="#0b121d", fg=TEXT, insertbackground=TEXT,
                     font=("Segoe UI", -16), relief="flat", highlightthickness=1,
                     highlightbackground="#394c61", highlightcolor=GOLD)
    entry.insert(0, str(value))
    return entry


def popup(app, title):
    win = tk.Toplevel(app.root, bg=BG, padx=18, pady=14)
    win.title(title)
    win.resizable(False, False)
    win.attributes("-topmost", True)
    win.bind("<Escape>", lambda _: win.destroy())
    win.grab_set()
    return win


def settings_dialog(app, defaults=False):
    win = popup(app, "Настройки дальномера")
    cfg = Settings() if defaults else app.cfg
    w, h = app.screen
    label(win, f"Миникарта    /    {w} × {h}", 18, GOLD, True).pack(fill="x")
    inputs = {}
    flags = {}

    def check(parent, key, title, initial):
        value = flags[key] = tk.BooleanVar(value=initial)
        tk.Checkbutton(parent, text=title, variable=value, bg=BG, fg=TEXT, selectcolor=PANEL,
                       font=("Segoe UI", -14), activeforeground=GOLD, activebackground=BG,
                       highlightthickness=0).pack(side="left", padx=(0, 10))

    def row():
        group = tk.Frame(win, bg=BG)
        group.pack(fill="x", pady=4)
        return group

    def add(parent, key, title, value, width=7):
        label(parent, title, 14, SUB).pack(side="left", padx=(0, 6))
        inputs[key] = entry = field(parent, value, width)
        entry.pack(side="left", padx=(0, 12), ipady=3)

    region = cfg.region or auto_region(app.screen)
    check(row(), "auto", "Автоматически по разрешению экрана", cfg.region is None)
    group = row()
    for key, title in (("x", "Слева"), ("y", "Сверху"), ("side", "Сторона, пикс.")):
        add(group, key, title, getattr(region, key))
    def toggle_region(*_):
        for key in ("x", "y", "side"):
            inputs[key].configure(state="disabled" if flags["auto"].get() else "normal",
                                  disabledbackground=PANEL, disabledforeground=SUB)
    flags["auto"].trace_add("write", toggle_region)
    toggle_region()
    label(win, "Клавиши и мышь", 18, GOLD, True).pack(fill="x", pady=(12, 3))
    for key, title in (("distance", "Замер"), ("scale", "Калибровка")):
        group = row()
        add(group, key, title, getattr(cfg, key), 13)
        label(group, "Мышь", 14, SUB).pack(side="left", padx=6)
        name = key + "_mouse"
        combo = inputs[name] = ttk.Combobox(group, state="readonly", values=MOUSE, width=9)
        combo.set(getattr(cfg, name))
        combo.pack(side="left")
    label(win, "Пример комбинации — Ctrl+F3. Пустое поле отключает кнопку.", 13, SUB).pack(fill="x")
    check(row(), "game_only", "Слушать кнопки только в активном окне War Thunder", cfg.game_only)
    check(row(), "use_heights", "Учитывать перепад высот по рельефу карты", cfg.use_heights)
    label(win, "Оверлей", 18, GOLD, True).pack(fill="x", pady=(10, 4))
    group = row()
    add(group, "left", "Слева", cfg.left)
    add(group, "top", "Сверху", cfg.top)
    group = row()
    add(group, "delay", "Задержка снимка, мс", cfg.delay)
    add(group, "duration", "Показ, с", cfg.duration)
    group = row()
    for key, title in (("show_distance", "Дистанция"), ("show_bearing", "Азимут"),
                       ("transparent", "Полупрозрачная панель")):
        check(group, key, title, getattr(cfg, key))
    error = label(win, "", 13, RED, wraplength=480)
    error.pack(fill="x", pady=4)

    def apply_settings(preview=False):
        try:
            values = {k: v.get().strip() for k, v in inputs.items()}
            custom = None
            if not flags["auto"].get():
                custom = Region(*(int(values[k]) for k in ("x", "y", "side")))
            updated = Settings(**{k: values[k] for k in ("distance", "scale", "distance_mouse", "scale_mouse")},
                               **{k: int(values[k]) for k in ("delay", "left", "top")},
                               **{k: v.get() for k, v in flags.items() if k != "auto"},
                               duration=float(values["duration"].replace(",", ".")), region=custom)
            updated.validate(app.screen)
            if preview:
                error.config(text="")
                terrain = Relief("avg_greece", 68, 83, 1109) if updated.use_heights else None
                app.overlay.show(Display(1109, 15.2, 225, relief=terrain), updated)
                return
            updated.save()
        except (ValueError, OSError) as exc:
            error.config(text="Проверьте числовые поля." if str(exc).startswith(("invalid", "could")) else str(exc))
            return
        win.destroy()
        app.configure(updated)

    def reset():
        win.destroy()
        settings_dialog(app, defaults=True)

    group = row()
    button(group, "Сбросить поля", reset).pack(side="left")
    button(group, "Сохранить", apply_settings, True).pack(side="right")
    button(group, "Предпросмотр", lambda: apply_settings(True)).pack(side="right", padx=10)
    win.bind("<Destroy>", lambda event: app.overlay.hide() if event.widget is win else None)


def calibration_dialog(app, image, live):
    win = popup(app, "Ручной масштаб")
    label(win, "Длина линейки в метрах", 18, GOLD, True).pack(fill="x")
    label(win, "Введите число с карты. Если сетка не видна, нажмите на оба\n"
               "конца чёрной линейки или на соседние пересечения сетки.", 14, SUB).pack(fill="x", pady=6)
    size = min(500, app.screen[1] - 264)
    canvas = tk.Canvas(win, width=size, height=size, highlightthickness=0, cursor="crosshair")
    canvas.pack(pady=5)
    canvas.photo = ImageTk.PhotoImage(image.resize((size, size)))
    canvas.create_image(0, 0, image=canvas.photo, anchor="nw")
    points = []
    try:
        step = grid_spacing(image, app.screen if live else None)
    except ValueError:
        step = None
    status = label(win, f"По сетке  ·  {step:.2f} пикс. на клетку" if step else "Укажите две точки", 14, TEAL)
    status.pack(fill="x")
    group = tk.Frame(win, bg=BG)
    group.pack(fill="x", pady=6)
    entry = field(group, "")
    entry.pack(side="left", ipady=4)
    label(group, "м", 15).pack(side="left", padx=6)
    if live:
        label(win, "Ручной режим действует до нажатия «Авто» или выхода.", 13, SUB).pack(fill="x")

    def mark(event):
        if len(points) == 2:
            points.clear()
            canvas.delete("point")
        x, y = event.x, event.y
        points.append((x, y))
        canvas.create_oval(x-3, y-3, x+3, y+3, outline=GOLD, width=2, tags="point")
        if len(points) == 2:
            canvas.create_line(*points[0], x, y, fill=GOLD, tags="point")
            status.configure(text=f"Отрезок  ·  {length():.2f} пикс.")
        else:
            status.configure(text="Укажите вторую точку")

    def length():
        return math.dist(*points)*image.width/size if len(points) == 2 else step

    def confirm(*_):
        try:
            if len(points) == 1 or not length():
                raise ValueError
            metres = float(entry.get().replace(",", "."))
            calibrate(metres, length())
        except ValueError:
            status.configure(text="Проверьте длину в метрах и выбранные точки.", fg=RED)
            return
        win.destroy()
        app.use_scale(image, Scale(metres, length(), "вручную"), live)

    canvas.bind("<Button-1>", mark)
    button(group, "Применить", confirm, True).pack(side="right")
    win.bind("<Return>", confirm)
    win.after(100, entry.focus_force)
