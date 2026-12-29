"""Read local War Thunder ground levels. No game files are modified.

DBLD/HM2 and DxP2 layout adapted from ShioUmiusi/WT-MAP-ANALYZE
(see vendor/WT-MAP-ANALYZE-LICENSE.txt). Decoder: oozextract 0.5.8.
"""
import io
import os
from pathlib import Path
import struct

import cv2
import numpy as np
from PIL import Image

from .core import ROOT


def game_folder():
    path = os.environ.get("WT_GAME_DIR")
    if path:
        return Path(path)
    local = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "WarThunder"
    steam = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Steam/steamapps/common/War Thunder"
    for candidate in (local, steam):
        if (candidate / "content/base/res/locations_maps.dxp.bin").exists():
            return candidate
    return local


class Decoder:
    """The shipped decoder is built from distance/codec using oozextract."""
    def __init__(self):
        import ctypes
        self.library = ctypes.CDLL(str(ROOT / "distance/vendor/terrain_codec.dll"))
        self.unpack = self.library.decode
        self.unpack.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
        self.unpack.restype = ctypes.c_size_t

    def decode(self, raw, size):
        if not (0 < size <= 48*1024**2 and 0 < len(raw) <= 48*1024**2):
            raise ValueError("Недопустимый размер данных карты")
        result = np.empty(size, dtype=np.uint8)
        if self.unpack(raw, len(raw), result.ctypes.data, size) != size:
            raise ValueError("Не удалось распаковать карту")
        return result.tobytes()


def levels(game):
    return {f.stem: f for f in (game / "levels").glob("avg_*.bin")}


def hm_block(file):
    header = file.read(16)
    if header[:8] != b"DBLD3x64":
        raise ValueError("Неизвестный формат локации")
    file.seek(int.from_bytes(header[12:], "little"), 1)
    while len(record := file.read(8)) == 8:
        size, tag = struct.unpack("<I4s", record)
        if size < 4 or tag == b"\0END":
            break
        if tag == b"\0HM2":
            return size-4
        file.seek(size-4, 1)
    raise ValueError("Нет сетки высот HM2")


def height_info(path):
    with path.open("rb") as file:
        hm_block(file)
        step, _, _, x, y, width, height = struct.unpack("<5f2I", file.read(28))
    return step, width & 0xffffff, height & 0x7fffffff, x, y


def read_heights(path, decoder):
    """Return original north-up sample grid in metres, plus grid spacing."""
    with path.open("rb") as file:
        size = hm_block(file)
        end = file.tell()+size
        step, low, span, _, _, w, h, flags = struct.unpack("<5f2I16xI", file.read(48))
        version, width, height = w >> 24, w & 0xffffff, h & 0x7fffffff
        if not (version == 2 and (flags & 255) == 3 and 0 < step <= 16
                and 0 < width == height <= 4096 and width % 8 == 0):
            raise ValueError("Неподдерживаемая сетка высот")

        def chunk(expected):
            record, = struct.unpack("<I", file.read(4))
            length = record & 0xffffff
            if record >> 24 != 128 or file.tell()+length > end:
                raise ValueError("Неподдерживаемый блок HM2")
            return decoder.decode(file.read(length), expected)

        samples = width*height
        block_bytes = samples//16
        hierarchy = (flags >> 8) & 15
        nodes = ((width >> hierarchy)**2-1)//3 if hierarchy else 0
        split = flags & ~4095
        raw = chunk(block_bytes+16*nodes+(0 if split else samples))
        if split:
            data = bytearray()
            for start in range(0, samples, split):
                data.extend(chunk(min(split, samples-start)))
        else:
            data = memoryview(raw)[block_bytes:block_bytes+samples]
    params = np.frombuffer(raw, "<u2", count=block_bytes//2).reshape(-1, 2)
    offsets = np.frombuffer(data, np.uint8).reshape(-1, 64)
    grid = np.empty((height, width), dtype=np.float32)
    # Each 8 x 8 block encodes minimum, range, and delta-coded sample bytes.
    for y in range(0, height, 128):
        interval = slice(y*width//64, (y+128)*width//64)
        diff = np.cumsum(offsets[interval], axis=1, dtype=np.uint8).astype(np.uint32)
        limits = params[interval].astype(np.uint32)
        vals = limits[:, :1] + (diff*limits[:, 1:]+127)//255
        tile = vals.reshape(-1, width//8, 8, 8).transpose(0, 2, 1, 3).reshape(-1, width)
        grid[y:y+128] = tile
    grid *= span/65535
    grid += low
    if not np.isfinite(grid).all():
        raise ValueError("Повреждённые высоты")
    return grid[::-1], step


class MapPack:
    """Read only the directory and selected ground-map records of a local pack."""
    def __init__(self, path):
        self.path = path
        self.entries = {}
        with path.open("rb") as file:
            signature, version, count, size = struct.unpack("<4sIII", file.read(16))
            if signature != b"DxP2" or version not in (2, 3) or size > 16*1024**2 or count > 10000:
                raise ValueError("Неизвестная версия карты")
            table = file.read(size)
        names, headers, records = struct.unpack_from("<I12xI12xI", table)
        for i in range(count):
            at, = struct.unpack_from("<Q", table, names + 8*i)
            name = table[at:at+255].split(b"\0")[0].split(b"*")[0].decode("latin1")
            if not name.startswith("avg_"):
                continue
            fmt, flags, w, h, total = struct.unpack_from("<4sIHH8xI", table, headers+i*32+4)
            offset, length = struct.unpack_from("<II", table, records + (24*i+12 if version == 2 else 12*i+4))
            self.entries[name] = (fmt, flags, w, h, total, offset, length)

    def reference(self, name, decoder):
        asset = {"avg_football_field": "avg_football_field_map",
                 "avg_maginot_rework": "avg_maginot_tankmap"}.get(name, name+"_tankmap")
        fmt, flags, w, h, total, offset, length = self.entries[asset]
        if fmt != b"DXT1" or not 128 <= w == h <= 4096 or length > 32*1024**2:
            raise ValueError("Неизвестный формат миникарты")
        with self.path.open("rb") as file:
            file.seek(offset)
            raw = file.read(length)
        if (flags & 0xe0000000) == 0x60000000:
            raw = decoder.decode(raw, total)
        surface = w*h//2
        if len(raw) < surface:
            raise ValueError("Нет изображения миникарты")
        start = len(raw)-surface if flags & 0x40000 else 0
        header = bytearray(128)
        struct.pack_into("<4sIIIII", header, 0, b"DDS ", 124, 0x81007, h, w, surface)
        struct.pack_into("<II4s", header, 76, 32, 4, fmt)
        struct.pack_into("<I", header, 108, 0x1000)
        with Image.open(io.BytesIO(header+raw[start:start+surface])) as img:
            gray = np.asarray(img.convert("L"))
        return cv2.resize(gray, (768, 768), interpolation=cv2.INTER_AREA)
