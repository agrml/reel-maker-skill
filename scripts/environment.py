import importlib.util
import platform
import shutil
import subprocess
import sys
from importlib.metadata import version
from typing import Final

MINIMUM_PYTHON: Final[tuple] = (3, 10)
MINIMUM_PILLOW: Final[tuple] = (10, 1)


def check_environment() -> None:
    """
    Stop with the list of everything this computer lacks and how to get it

    Runs before the other modules are imported, so it stays readable for old Python versions.
    """
    if platform.system() != "Darwin":
        sys.exit("This skill runs on macOS only: tracking and color use Apple's Vision and Core Image")

    missing = []
    if sys.version_info < MINIMUM_PYTHON:
        missing.append(
            f"Python {_join(MINIMUM_PYTHON)} or newer, {sys.executable} is {platform.python_version()}: "
            "brew install python"
        )
    if importlib.util.find_spec("PIL") is None:
        missing.append(f"Pillow for {sys.executable}: install it into a virtual environment, see SKILL.md")
    elif tuple(int(part) for part in version("Pillow").split(".")[:2]) < MINIMUM_PILLOW:
        missing.append(f"Pillow {_join(MINIMUM_PILLOW)} or newer, this one is {version('Pillow')}")
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        missing.append("ffmpeg: brew install ffmpeg")
    if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode != 0:
        missing.append("the Swift compiler: xcode-select --install")
    if missing:
        sys.exit("Missing on this Mac:\n" + "\n".join(f"- {item}" for item in missing))


def _join(numbers: tuple) -> str:
    return ".".join(str(number) for number in numbers)
