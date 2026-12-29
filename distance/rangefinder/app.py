"""Single-window desktop client. Tk stays on the main thread."""
from concurrent.futures import ThreadPoolExecutor
import logging
from logging.handlers import RotatingFileHandler
import tkinter as tk
from tkinter import filedialog

from PIL import Image, ImageGrab, ImageTk

from .core import DATA, Detector, NotFound, auto_region, measure
from .dialogs import (BG, PANEL, GOLD, SUB, TEAL, TEXT, RED, button, label,
                      settings_dialog, calibration_dialog)
from .scale import automatic, ScaleError
from .hud import Display
from .terrain import Terrain, map_title
from .settings import HOME, Settings
from .windows import Hotkeys, Overlay, in_game, init_dpi, screen_size


class Analyzer:
    detector = None
    terrain = None

    def analyze(self, image, screen=None, manual=None, use_heights=True):
        scale = manual or automatic(image, screen)
        if self.detector is None:
            self.detector = Detector()
        try:
            pair = self.detector.detect(image)
            result = measure(*pair, scale.factor)
        except NotFound as exc:
            return scale, None, str(exc), None, ""
        relief = None
        note = "Рельеф отключён"
        if use_heights:
            try:
                if self.terrain is None:
                    self.terrain = Terrain()
                note = "Карта не распознана" if self.terrain.refs else "Нет файлов рельефа"
                relief = self.terrain.lookup(image, scale.factor, result)
            except ValueError as exc:
                note = str(exc)
            except Exception:
                logging.exception("Terrain unavailable")
                note = "Рельеф недоступен"
        return scale, result, "", relief, note


class App:
    def __init__(self, root):
        self.root = root
        root.title("Дальномер  ·  WT Map Finder 1.3")
        root.resizable(False, False)
        root.configure(bg=BG, padx=20, pady=16)
        self.screen = screen_size()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.analyzer = Analyzer()
        self.overlay = Overlay(root)
        self.busy = False
        self.manual = self.image = None
        self.live = False
        self.example_index = 0
        self.build()
        try:
            self.configure(Settings.load(self.screen))
        except (ValueError, TypeError, OSError):
            self.configure(Settings())
            self.status("Ошибка настроек. Применены стандартные параметры.", RED)
        else:
            self.example()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(25, self.poll)

    def build(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", pady=(0, 14))
        label(top, "Дальномер", 26, TEXT, True).pack(side="left")
        label(top, "WT  /  MAP FINDER  1.3", 13, GOLD, True).pack(side="left", padx=14, pady=(7, 0))
        button(top, "Настройки", lambda: self.dialog(settings_dialog)).pack(side="right")
        body = tk.Frame(self.root, bg=BG)
        body.pack()
        self.size = min(424, self.screen[1]-245)
        self.canvas = tk.Canvas(body, width=self.size, height=self.size, bg=PANEL, highlightthickness=0)
        self.canvas.pack(side="left")
        card = tk.Frame(body, bg=PANEL, padx=17, pady=12, width=327, height=self.size)
        card.pack(side="left", padx=(14, 0))
        card.pack_propagate(False)
        self.origin = label(card, "МИНИКАРТА", 13, TEAL, True)
        self.origin.pack(fill="x")
        self.distance_title = label(card, "Дистанция", 14, SUB)
        self.distance_title.pack(fill="x", pady=(6, 0))
        self.distance = label(card, "—", 41, TEXT, True)
        self.distance.pack(fill="x")
        readings = tk.Frame(card, bg=PANEL)
        readings.pack(fill="x", pady=(2, 0))
        for col, text in enumerate(("Азимут", "Перепад", "По карте")):
            readings.columnconfigure(col, weight=1, uniform="values")
            label(readings, text, 13, SUB).grid(row=0, column=col, sticky="w")
        self.bearing = label(readings, "—", 20, TEXT, True)
        self.delta = label(readings, "—", 20, TEAL, True)
        self.flat = label(readings, "—", 20, TEXT, True)
        for col, widget in enumerate((self.bearing, self.delta, self.flat)):
            widget.grid(row=1, column=col, sticky="w")
        self.heights = label(card, "", 13, SUB)
        self.heights.pack(fill="x", pady=(4, 0))
        tk.Frame(card, height=1, bg="#334357").pack(fill="x", pady=10)
        self.scale_info = label(card, "Масштаб", 17, GOLD, True)
        self.scale_info.pack(fill="x")
        self.details = label(card, "", 13, SUB)
        self.details.pack(fill="x")
        self.conf = label(card, "", 13, SUB)
        self.conf.pack(fill="x", pady=(6, 0))
        group = tk.Frame(card, bg=PANEL)
        group.pack(side="bottom", fill="x")
        button(group, "Ввести вручную", self.manual_dialog).pack(side="left")
        button(group, "Авто", self.reset_scale).pack(side="right")
        self.mode = label(card, "", 13, TEAL, True)
        self.mode.pack(side="bottom", fill="x", pady=5)
        actions = tk.Frame(self.root, bg=BG)
        actions.pack(fill="x", pady=(14, 8))
        button(actions, "Снять миникарту", lambda: self.capture("distance"), True).pack(side="left")
        button(actions, "Пример", self.example).pack(side="left", padx=8)
        button(actions, "Открыть файл", self.open_image).pack(side="left")
        button(actions, "Сохранить кадр", self.save_image).pack(side="right")
        self.message = label(self.root, "", 14, TEXT, wraplength=self.size+325, justify="left")
        self.message.pack(fill="x")
        self.info = label(self.root, "", 13, SUB)
        self.info.pack(fill="x", pady=(5, 0))

    def configure(self, cfg):
        self.cfg = cfg
        self.hotkeys = Hotkeys(cfg)
        self.region = cfg.region or auto_region(self.screen)
        self.manual = None
        self.overlay.hide()
        self.mode_text()
        keys = cfg.distance or cfg.distance_mouse or "—"
        scale = cfg.scale or cfg.scale_mouse or "—"
        context = "только в игре" if cfg.game_only else "во всех окнах"
        self.info.config(text=f"Замер  {keys}    /    Калибровка  {scale}    ·    {context}    ·    "
                         f"Область  {self.region.side} × {self.region.side}  от  {self.region.x}, {self.region.y}")
        self.status("Настройки применены. Для нового замера снимите миникарту.")

    def mode_text(self):
        self.mode.config(text="Ручной режим включён" if self.manual else "Автоматический масштаб",
                         fg=GOLD if self.manual else TEAL)

    def status(self, text, color=TEXT):
        self.message.config(text=text, fg=color)

    def dialog(self, callback, *args):
        if not self.busy and self.root.grab_current() is None:
            callback(self, *args)

    def poll(self):
        for action in self.hotkeys.poll():
            if self.busy or self.root.grab_current() is not None or self.root.focus_displayof():
                continue
            if not self.cfg.game_only or in_game():
                self.capture(action, hotkey=True)
        self.root.after(25, self.poll)

    def capture(self, action, hotkey=False, retry=False):
        if self.busy:
            return
        if self.screen != screen_size():
            self.status("Разрешение изменилось. Перезапустите дальномер.", RED)
            self.overlay.show("Изменилось разрешение экрана", self.cfg)
            return
        self.busy = True
        self.overlay.hide()
        self.status("Ожидание снимка…")
        if not hotkey:
            self.root.withdraw()

        def take():
            try:
                if hotkey and self.cfg.game_only and not in_game():
                    self.status("Снимок отменён. Игра потеряла фокус.")
                    return
                image = ImageGrab.grab(bbox=self.region.box)
            except Exception:
                logging.exception("capture")
                self.status("Не удалось сделать снимок миникарты.", RED)
                self.overlay.show("Ошибка захвата миникарты", self.cfg)
                return
            finally:
                self.busy = False
                if not hotkey:
                    self.root.deiconify()
            if action == "scale":
                self.dialog(calibration_dialog, image, True)
            else:
                self.process(image, "МИНИКАРТА", live=True,
                             can_retry=hotkey and self.cfg.game_only and not retry)

        delay = 160 if retry else max(80 if not hotkey else 16, self.cfg.delay)
        self.root.after(delay, take)

    def example(self):
        if self.busy:
            return
        number = (15, 25)[self.example_index]
        self.example_index = 1 - self.example_index
        self.load(DATA / f"images/Map{number}.png", f"ПРИМЕР  /  MAP {number}")

    def open_image(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(filetypes=[("Снимок", "*.png *.jpg *.jpeg *.bmp")])
        if path:
            self.load(path, "ФАЙЛ")

    def load(self, path, title):
        try:
            with Image.open(path) as source:
                w, h = source.size
                if w != h:
                    region = self.region if source.size == self.screen else auto_region(source.size)
                    source = source.crop(region.box)
                if not 120 <= source.width <= 4096:
                    raise ValueError
                self.process(source.convert("RGB"), title)
        except (OSError, ValueError, Image.DecompressionBombError):
            self.status("Не удалось открыть снимок. Проверьте формат и размер.", RED)

    def save_image(self):
        if self.busy or self.image is None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png")])
        if path:
            try:
                self.image.save(path, format="PNG")
                self.status("Снимок миникарты сохранён.")
            except OSError:
                self.status("Не удалось сохранить снимок.", RED)

    def manual_dialog(self):
        if self.image is not None:
            self.dialog(calibration_dialog, self.image, self.live)

    def use_scale(self, image, scale, live):
        if live:
            self.manual = scale
            self.mode_text()
        self.process(image, "МИНИКАРТА" if live else "ФАЙЛ  /  ВРУЧНУЮ", live, scale)

    def reset_scale(self):
        if self.busy:
            return
        self.manual = None
        self.mode_text()
        if self.image is not None:
            self.process(self.image, "МИНИКАРТА" if self.live else "СНИМОК  /  АВТО", self.live)

    def process(self, image, title, live=False, override=None, can_retry=False):
        self.busy = True
        self.can_retry = can_retry
        self.image, self.live = image, live
        self.origin.config(text=title)
        self.status("Распознаю миникарту…")
        self.distance.config(text="—")
        self.distance_title.config(text="Дистанция")
        self.delta.config(text="—")
        self.flat.config(text="—")
        self.heights.config(text="")
        self.bearing.config(text="—")
        self.details.config(text="")
        self.conf.config(text="")
        self.scale_info.config(text="Масштаб  ·  —")
        self.canvas.delete("all")
        self.photo = ImageTk.PhotoImage(image.resize((self.size, self.size)))
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        task = self.pool.submit(self.analyzer.analyze, image, self.screen if live else None,
                                override or (self.manual if live else None), self.cfg.use_heights)
        self.root.after(20, self.finish, task)

    def finish(self, task):
        if not task.done():
            self.root.after(20, self.finish, task)
            return
        self.busy = False
        try:
            scale, result, error, relief, note = task.result()
        except ScaleError as exc:
            if self.can_retry and in_game():
                self.capture("distance", hotkey=True, retry=True)
                return
            shortcut = self.cfg.scale or self.cfg.scale_mouse or "«Ввести вручную»"
            self.error(f"{exc} Повторите замер или нажмите {shortcut}.")
            return
        except Exception:
            logging.exception("analysis")
            self.error("Ошибка анализа. Подробности в файле WTMapFinder/error.log.")
            return
        self.scale_info.config(text=f"{scale.metres:g} м  /  {scale.pixels:.1f} пикс.")
        self.details.config(text=f"{scale.factor:.3f} м/пикс.   ·   {scale.source}")
        if error:
            if self.can_retry and in_game():
                self.capture("distance", hotkey=True, retry=True)
                return
            self.error(f"{error}. Проверьте миникарту.")
            return
        p, m = result.player, result.marker
        factor = self.size / self.image.width
        coords = [n*factor for n in (p.x, p.y, m.x, m.y)]
        self.canvas.create_line(*coords, fill=GOLD, dash=(5, 4), width=2)
        for x, y, color in ((*coords[:2], TEAL), (*coords[2:], GOLD)):
            self.canvas.create_oval(x-12, y-12, x+12, y+12, width=2, outline=color)
        self.conf.config(text=f"Танк  {p.confidence:.0%}    ·    Метка  {m.confidence:.0%}")
        self.flat.config(text=f"{result.distance:.0f} м")
        if relief:
            source = "СНИМОК" if not self.live else "КАРТА"
            self.origin.config(text=f"{source}  ·  {map_title(relief.name)}")
            self.distance_title.config(text="Дистанция по прямой")
            self.delta.config(text=relief.delta_text)
            heights = f"Танк {relief.player:.1f} м    ·    Метка {relief.marker:.1f} м"
            self.heights.config(text=heights.replace(".", ","))
        else:
            self.distance_title.config(text="Дистанция по карте")
            self.heights.config(text=note if not p.edge else "Стрелка на краю карты")
        actual = relief.distance if relief else result.distance
        distance = f"{actual:.0f} м"
        bearing = f"{round(result.bearing, 1) % 360:.1f}°".replace(".", ",")
        self.distance.config(text=distance)
        self.bearing.config(text=bearing)
        warning = "Танк на краю карты. Результат приблизительный." if p.edge else ""
        if self.live:
            self.overlay.show(Display(actual, result.bearing, scale.metres,
                                      bool(self.manual), p.edge, relief), self.cfg)
        hint = "Проверка по снимку. В игре поставьте жёлтую метку и нажмите кнопку замера."
        if self.manual and self.live:
            hint = "Ручной масштаб. При смене карты нажмите «Авто»."
        elif self.live:
            hint = "Замер выполнен."
        self.status(warning or hint,
                    GOLD if warning else TEAL)

    def error(self, text):
        self.status(text, RED)
        if self.live:
            self.overlay.show(text, self.cfg)

    def close(self):
        self.overlay.hide()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def run():
    init_dpi()
    HOME.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.WARNING, handlers=[
        RotatingFileHandler(HOME / "error.log", maxBytes=256000, backupCount=1, encoding="utf-8", delay=True)
    ])
    root = tk.Tk()
    root.report_callback_exception = lambda *exc: logging.error("Tk", exc_info=exc)
    App(root)
    root.mainloop()
