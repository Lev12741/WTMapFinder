"""Build on Windows with Python 3.12 and PyInstaller installed in the active venv."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
arguments = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onefile",
    "--name", "WTMapFinder", "--noupx",
    "--add-binary", f"{root / 'distance/vendor/terrain_codec.dll'};distance/vendor",
    "--add-data", f"{root / 'distance/vendor/bounds.json'};distance/vendor",
    "--add-data", f"{root / 'distance/vendor/*.txt'};distance/vendor",
]
for relative in ("distance/code/yolo5/best.onnx", "distance/code/yolo5/LICENSE",
                 "data/images/Map15.png", "data/images/Map25.png"):
    arguments.extend(["--add-data", f"{root / relative};{Path(relative).parent}"])
for folder in sorted((root / "data").glob("resolution_*")):
    arguments.extend(["--add-data", f"{folder / '*letter.png'};data/{folder.name}"])
subprocess.run(arguments + sys.argv[1:] + [str(root / "distance/miniKarta.py")], check=True)
