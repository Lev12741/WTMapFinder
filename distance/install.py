"""Create an isolated environment, leaving the system Python alone."""
from pathlib import Path
import subprocess
import venv

base = Path(__file__).resolve().parent
env = base / ".venv"
venv.create(env, with_pip=True)
subprocess.run([str(env / "Scripts/python.exe"), "-m", "pip", "install",
                "-r", str(base / "requirements.txt")], check=True)
