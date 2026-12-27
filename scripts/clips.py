import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from errors import ClipError

VIDEO_SUFFIXES: Final[frozenset[str]] = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".webm"})
HDR_TRANSFERS: Final[frozenset[str]] = frozenset({"arib-std-b67", "smpte2084"})
SUPPORTED_COLOR_SPACES: Final[frozenset[str]] = frozenset({"bt709", "smpte170m", "bt470bg", "bt2020nc"})
# What players assume for a clip that does not name its color space
UNTAGGED_COLOR_SPACE: Final[str] = "bt709"


@dataclass(frozen=True)
class Clip:
    path: Path
    width: int
    height: int
    duration: float
    # None when the file does not tell
    frames_per_second: float | None
    color_space: str
    is_full_range: bool
    is_hdr: bool

    @property
    def is_vertical(self) -> bool:
        return self.height > self.width


def probe_clip(*, path: Path) -> Clip:
    """
    Read what a clip looks like on screen, so width and height are swapped for clips stored rotated
    """
    if not path.is_file():
        raise ClipError(f"{path}: no such file")

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,duration,avg_frame_rate,color_space,color_range,color_transfer:stream_side_data=rotation"
         ":format=duration", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if probe.returncode != 0:
        raise ClipError(f"{path}: {probe.stderr.strip()}")

    data = json.loads(probe.stdout)
    if not data["streams"]:
        raise ClipError(f"{path}: no video in this file")

    stream = data["streams"][0]
    rotation = next((item["rotation"] for item in stream.get("side_data_list", []) if "rotation" in item), 0)
    is_rotated = abs(rotation) % 180 == 90
    return Clip(
        path=path,
        width=stream["height"] if is_rotated else stream["width"],
        height=stream["width"] if is_rotated else stream["height"],
        # Some containers give the duration of the whole file only
        duration=float(stream["duration"] if "duration" in stream else data["format"]["duration"]),
        frames_per_second=_parse_rate(text=stream["avg_frame_rate"]),
        color_space=stream.get("color_space", UNTAGGED_COLOR_SPACE),
        is_full_range=stream.get("color_range") == "pc",
        is_hdr=stream.get("color_transfer") in HDR_TRANSFERS,
    )


def probe_plain_clip(*, path: Path) -> Clip:
    clip = probe_clip(path=path)
    if clip.is_hdr or clip.color_space not in SUPPORTED_COLOR_SPACES:
        kind = "HDR clip" if clip.is_hdr else f"clip in the color space {clip.color_space}"
        raise ClipError(
            f"{path.name}: {kind}. Convert it and put the full path of the copy into the plan: "
            f"avconvert --source '{path}' --output <copy>.mov --preset PresetHighestQuality"
        )

    return clip


def find_videos(*, paths: list[Path]) -> list[Path]:
    """
    Videos of the folders and their subfolders, without the hidden files that macOS adds on memory cards
    """
    videos = []
    for path in paths:
        if path.is_dir():
            videos.extend(sorted(
                item for item in path.rglob("*")
                if item.suffix.lower() in VIDEO_SUFFIXES and not item.name.startswith(".") and item.is_file()
            ))
        else:
            videos.append(path)

    if not videos:
        raise ClipError(f"No videos in {', '.join(str(path) for path in paths)}")

    return videos


def _parse_rate(*, text: str) -> float | None:
    numerator, denominator = map(int, text.split("/"))
    return numerator / denominator if numerator and denominator else None
