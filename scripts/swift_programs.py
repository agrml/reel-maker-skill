import subprocess
from pathlib import Path

from errors import RenderError


def compile_program(*, source: Path, folder: Path) -> Path:
    """
    Build a Swift file into the folder, or take the program that is already there and newer than its source
    """
    program = folder / source.stem
    if not program.exists() or program.stat().st_mtime < source.stat().st_mtime:
        compiled = subprocess.run(
            ["swiftc", "-O", "-o", str(program), str(source)], stderr=subprocess.PIPE, text=True,
        )
        if compiled.returncode != 0:
            raise RenderError(f"Apple's Swift compiler could not build {source.name}:\n{compiled.stderr.strip()}")

    return program
