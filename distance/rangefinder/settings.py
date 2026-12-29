"""Validated, local settings. Store no images, keys pressed or map history."""
from dataclasses import asdict, dataclass, fields
import json
import os
from pathlib import Path
import tempfile

from .core import Region, auto_region

HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "WTMapFinder"
CONFIG = HOME / "settings.json"
MOUSE = ("", "middle", "x1", "x2", "left", "right")
CODES = {
    "ctrl": 17, "alt": 18, "shift": 16, "space": 32, "tab": 9,
    "left": 1, "right": 2, "middle": 4, "x1": 5, "x2": 6,
    "insert": 45, "delete": 46, "home": 36, "end": 35, "pageup": 33, "pagedown": 34,
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{i}": 111 + i for i in range(1, 25)},
    **{f"num{i}": 96 + i for i in range(10)},
}


def shortcut(text):
    if not text.strip():
        return frozenset()
    keys = [k.strip().lower().strip("<>") for k in text.split("+")]
    if (any(k not in CODES for k in keys) or len(set(keys)) != len(keys)
            or not set(keys).difference(("alt", "ctrl", "shift"))):
        raise ValueError(f"Недопустимая комбинация «{text}». Пример: Ctrl+F3")
    return frozenset(CODES[k] for k in keys)


@dataclass(frozen=True)
class Settings:
    distance: str = "T"
    scale: str = "Ctrl+N"
    distance_mouse: str = ""
    scale_mouse: str = ""
    delay: int = 300
    duration: float = 11
    left: int = 15
    top: int = 15
    show_distance: bool = True
    show_bearing: bool = True
    transparent: bool = True
    game_only: bool = True
    use_heights: bool = True
    region: Region | None = None

    def bindings(self):
        bindings = {}
        for action in ("distance", "scale"):
            mouse = getattr(self, action + "_mouse")
            if mouse not in MOUSE:
                raise ValueError("Выберите кнопку мыши из списка.")
            for value in (getattr(self, action), mouse):
                keys = shortcut(value)
                if keys:
                    if any(keys <= other or other <= keys for other in bindings):
                        raise ValueError("Комбинации совпадают или входят одна в другую.")
                    bindings[keys] = action
        return bindings

    def validate(self, screen):
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "region":
                if value is not None and (not isinstance(value, Region)
                        or any(type(v) is not int for v in asdict(value).values())):
                    raise ValueError("Ошибка формата области.")
            elif f.name == "duration":
                if type(value) not in (int, float):
                    raise ValueError("Ошибка времени показа.")
            elif type(value) is not type(f.default):
                raise ValueError(f"Проверьте поле {f.name}.")
        self.bindings()
        if not (0 <= self.delay <= 3000 and 0.3 <= self.duration <= 60):
            raise ValueError("Задержка от 0 до 3000 мс, показ от 0,3 до 60 с.")
        if not (0 <= self.left < screen[0] and 0 <= self.top < screen[1]):
            raise ValueError("Координаты оверлея вне экрана.")
        if not self.show_distance and not self.show_bearing:
            raise ValueError("Включите показ дистанции или азимута.")
        (self.region or auto_region(screen)).validate(screen)
        return self

    def save(self, path=CONFIG):
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as tmp:
            json.dump({"version": 2, **asdict(self)}, tmp, ensure_ascii=False, indent=2)
        try:
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    @classmethod
    def load(cls, screen, path=CONFIG):
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Повреждён файл настроек.")
        if data.pop("version", 1) == 1 and data.get("duration") == 7:
            data["duration"] = cls.duration
        if data.get("region") is not None:
            data["region"] = Region(**data["region"])
        return cls(**data).validate(screen)
