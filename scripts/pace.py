import math
import statistics
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from errors import RenderError
from sampling import pick_frames, space_evenly
from timeline import Cut
from tracking import SAMPLE_WIDTH, TRACKING_FPS, Point, Samples, Track, get_sample_height

# Fast ground moves too far between the samples of the tracking, the registration needs small steps
ALIGNMENT_FPS: Final[int] = 30
ALIGNMENTS_PER_SAMPLE: Final[int] = ALIGNMENT_FPS // TRACKING_FPS
# The speed is measured over half a second, so that the jitter of tracking does not count as movement
STEP: Final[int] = TRACKING_FPS // 2


@dataclass(frozen=True)
class Ground:
    samples: Samples
    # How the ground moves between two frames of the alignment, None where they do not match
    shifts: tuple[tuple[float, ...] | None, ...]


def read_ground(*, cut: Cut, aligner: Path) -> Ground:
    """
    Decode the shot once, for the samples of the tracking and for the movement of the ground
    """
    width, height = SAMPLE_WIDTH, get_sample_height(clip=cut.clip)
    graph = (
        f"[0:v:0]{pick_frames(rate=ALIGNMENT_FPS)},scale={width}:{height},split[all][some];"
        f"[all]{space_evenly(rate=ALIGNMENT_FPS, output_rate=ALIGNMENT_FPS)}[steps];"
        f"[some]{pick_frames(rate=TRACKING_FPS)},{space_evenly(rate=TRACKING_FPS, output_rate=TRACKING_FPS)}[samples]"
    )
    raw = ["-f", "rawvideo", "-pix_fmt", "bgra"]
    with tempfile.TemporaryDirectory() as folder:
        samples_file = Path(folder) / "samples.bgra"
        decoder = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "videotoolbox", "-ss", str(cut.shot.start),
             "-t", str(cut.source_seconds), "-i", str(cut.clip.path), "-filter_complex", graph,
             "-map", "[steps]", *raw, "pipe:1", "-map", "[samples]", *raw, str(samples_file)],
            stdout=subprocess.PIPE,
        )
        aligned = subprocess.run(
            [str(aligner), str(width), str(height)], stdin=decoder.stdout, stdout=subprocess.PIPE, text=True,
        )
        decoder.stdout.close()
        if decoder.wait() != 0 or aligned.returncode != 0:
            raise RenderError(f"{cut.label}: measuring the movement of the ground failed")

        samples = Samples(width=width, height=height, pixels=samples_file.read_bytes())
    return Ground(samples=samples, shifts=tuple(
        None if line == "none" else tuple(float(number) for number in line.split())
        for line in aligned.stdout.splitlines()
    ))


def measure_pace(*, cut: Cut, track: Track, ground: Ground) -> float | None:
    """
    Speed of the subject over the ground as it looks in the reel, in frame sizes per second

    Compares where the subject went with where the ground under it went between the same two frames.
    """
    if not track.found:
        return None

    width, height, shifts = ground.samples.width, ground.samples.height, ground.shifts
    distances = []
    for index in range(len(track.found) - STEP):
        first, last = track.found[index], track.found[index + STEP]
        steps = shifts[index * ALIGNMENTS_PER_SAMPLE:(index + STEP) * ALIGNMENTS_PER_SAMPLE]
        if first is None or last is None or None in steps or len(steps) < STEP * ALIGNMENTS_PER_SAMPLE:
            continue

        place = Point(x=first.x * width, y=first.y * height)
        for shift in steps:
            place = _shift_point(point=place, shift=shift)
        distances.append(math.hypot(last.x * width - place.x, last.y * height - place.y))
    if not distances:
        return None

    source_pixels_per_second = statistics.median(distances) * cut.clip.width / width * TRACKING_FPS / STEP
    return source_pixels_per_second * cut.shot.speed / math.sqrt(cut.crop.width * cut.crop.height)


def _shift_point(*, point: Point, shift: tuple[float, ...]) -> Point:
    x, y, depth = (
        shift[row] * point.x + shift[row + 1] * point.y + shift[row + 2] for row in (0, 3, 6)
    )
    return Point(x=x / depth, y=y / depth)
