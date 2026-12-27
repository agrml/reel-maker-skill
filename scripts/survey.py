"""
Contact sheets of videos, every frame labelled with its second in the video, plus one line about each video

Usage: python3 -B survey.py <output folder> <video or folder>... [--fps 1] [--start SECONDS] [--end SECONDS] [--grid]

With --grid the frames are large and carry a coordinate grid in shares of the frame, to read off the box of a subject.
"""

import argparse
import glob
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from environment import check_environment

check_environment()

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from clips import Clip, find_videos, probe_clip  # noqa: E402
from errors import ClipError  # noqa: E402
from sampling import pick_frames, space_evenly  # noqa: E402

PARALLEL_VIDEOS: Final[int] = 4
GAP: Final[int] = 4
LABEL_FONT_SIZE: Final[int] = 18
GRID_STEPS: Final[int] = 20


@dataclass(frozen=True)
class Layout:
    long_edge: int
    short_edge: int
    horizontal_columns: int
    vertical_columns: int
    rows: int


OVERVIEW: Final[Layout] = Layout(long_edge=320, short_edge=180, horizontal_columns=6, vertical_columns=10, rows=6)
CLOSE_LOOK: Final[Layout] = Layout(long_edge=768, short_edge=432, horizontal_columns=2, vertical_columns=3, rows=2)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output_folder", type=Path)
    parser.add_argument("videos", type=Path, nargs="+")
    parser.add_argument("--fps", type=float, default=1.0)
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--end", type=float)
    parser.add_argument("--grid", action="store_true")
    arguments = parser.parse_args()

    try:
        videos = find_videos(paths=arguments.videos)
    except ClipError as error:
        sys.exit(str(error))

    def save_sheets(video: Path) -> str:
        try:
            return _describe_video(video=video, arguments=arguments)
        except (ClipError, subprocess.CalledProcessError) as error:
            broken.append(f"{video}: {error}")
            return f"{video}: SKIPPED"

    broken: list[str] = []
    with ThreadPoolExecutor(max_workers=PARALLEL_VIDEOS) as pool:
        for description in pool.map(save_sheets, videos):
            print(description)
    if broken:
        sys.exit("Without sheets:\n" + "\n".join(broken))


def _describe_video(*, video: Path, arguments: argparse.Namespace) -> str:
    clip = probe_clip(path=video)
    end = clip.duration if arguments.end is None else min(arguments.end, clip.duration)
    folder = arguments.output_folder / _get_folder_name(video=video)
    folder.mkdir(parents=True, exist_ok=True)
    sheets = _save_sheets(
        clip=clip, start=arguments.start, end=end, fps=arguments.fps, is_grid=arguments.grid, output_folder=folder,
    )
    orientation = "vertical" if clip.is_vertical else "horizontal"
    hdr = ", HDR" if clip.is_hdr else ""
    return (
        f"{_get_shown_name(video=video, places=arguments.videos)}: {orientation} {clip.width}x{clip.height}, "
        f"{clip.duration:.1f} s{hdr} -> {', '.join(map(str, sheets))}"
    )


def _get_folder_name(*, video: Path) -> str:
    """
    Cameras number the clips of every memory card from one, so equal names come from different folders
    """
    parent = video.resolve().parent
    return f"{parent.name}-{zlib.crc32(str(parent).encode()):08x}"


def _get_shown_name(*, video: Path, places: list[Path]) -> str:
    """
    The name to write into the plan: from the footage folder when there is only one, else the full path
    """
    if len(places) == 1:
        return str(video.relative_to(places[0])) if places[0].is_dir() else video.name

    return str(video.resolve())


def _save_sheets(*, clip: Clip, start: float, end: float, fps: float, is_grid: bool, output_folder: Path) -> list[Path]:
    if start >= end:
        raise ClipError(f"{clip.path.name}: nothing between {start:g} and {end:g} s")

    layout = CLOSE_LOOK if is_grid else OVERVIEW
    columns = layout.vertical_columns if clip.is_vertical else layout.horizontal_columns
    size = (layout.short_edge, layout.long_edge) if clip.is_vertical else (layout.long_edge, layout.short_edge)
    frames = _read_frames(clip=clip, start=start, end=end, fps=fps, size=size)
    is_whole = start == 0 and end == clip.duration
    details = "" if is_whole else f"_{start:g}-{end:g}"
    prefix = f"{clip.path.name}{details}_{fps:g}fps{'_grid' if is_grid else ''}"
    for outdated in output_folder.glob(f"{glob.escape(prefix)}_sheet_*.jpg"):
        outdated.unlink()

    width, height = size
    sheets = []
    for first in range(0, len(frames), columns * layout.rows):
        shown = frames[first:first + columns * layout.rows]
        rows = -(-len(shown) // columns)
        sheet = Image.new("RGB", (columns * (width + GAP), rows * (height + GAP)), "white")
        for position, frame in enumerate(shown):
            if is_grid:
                _draw_grid(frame=frame)
            _draw_label(frame=frame, place=(0, 0), text=f"{round(start + (first + position) / fps, 2):g} s")
            sheet.paste(frame, (position % columns * (width + GAP), position // columns * (height + GAP)))
        path = output_folder / f"{prefix}_sheet_{len(sheets) + 1}.jpg"
        sheet.save(path, quality=85)
        sheets.append(path)
    return sheets


def _read_frames(*, clip: Clip, start: float, end: float, fps: float, size: tuple[int, int]) -> list[Image.Image]:
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "videotoolbox", "-ss", str(start), "-t", str(end - start),
         "-i", str(clip.path), "-map", "0:v:0", "-vf",
         f"{pick_frames(rate=fps)},scale={size[0]}:{size[1]},{space_evenly(rate=fps, output_rate=fps)}",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, stdout=subprocess.PIPE,
    ).stdout
    length = size[0] * size[1] * 3
    return [
        Image.frombytes("RGB", size, raw[offset:offset + length]) for offset in range(0, len(raw) - length + 1, length)
    ]


def _draw_grid(*, frame: Image.Image) -> None:
    draw = ImageDraw.Draw(frame, "RGBA")
    for step in range(1, GRID_STEPS):
        x, y = frame.width * step // GRID_STEPS, frame.height * step // GRID_STEPS
        is_labelled = step % 2 == 0
        color = (255, 255, 0, 150 if is_labelled else 70)
        draw.line((x, 0, x, frame.height), fill=color)
        draw.line((0, y, frame.width, y), fill=color)
        if is_labelled:
            _draw_label(frame=frame, place=(x, frame.height - 22), text=f"{step / GRID_STEPS:g}")
            _draw_label(frame=frame, place=(frame.width - 36, y), text=f"{step / GRID_STEPS:g}")


def _draw_label(*, frame: Image.Image, place: tuple[int, int], text: str) -> None:
    draw, font = ImageDraw.Draw(frame), ImageFont.load_default(LABEL_FONT_SIZE)
    left, top = place
    draw.rectangle((left, top, left + draw.textlength(text, font=font) + 8, top + 22), fill="black")
    draw.text((left + 4, top + 2), text, fill="yellow", font=font)


if __name__ == "__main__":
    main()
