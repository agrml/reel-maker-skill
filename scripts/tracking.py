import array
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PIL import Image, ImageChops, ImageColor

from clips import Clip
from errors import PlanError, RenderError
from sampling import pick_frames, space_evenly
from timeline import Cut

TRACKING_FPS: Final[int] = 6
SAMPLE_WIDTH: Final[int] = 960
# Color is searched in frames this many times smaller
COLOR_REDUCTION: Final[int] = 2
# Apple's object tracker needs small steps between frames and enough detail
OBJECT_TRACKING_FPS: Final[int] = 30
MINIMUM_TRACKER_CONFIDENCE: Final[float] = 0.3
# A smaller patch of the subject's color is noise
MINIMUM_SUBJECT_PIXELS: Final[int] = 10
HUE_TOLERANCE_DEGREES: Final[int] = 25
MINIMUM_COLORFULNESS: Final[int] = 55
# A subject wider than the first window needs several steps to be covered
MAXIMUM_FOCUS_STEPS: Final[int] = 20
# A solid rectangle ends 1.7 spreads from its center
FOCUS_REACH: Final[float] = 2.0
SMOOTHING_RADIUS: Final[int] = 3


@dataclass(frozen=True)
class Point:
    x: float
    y: float


FRAME_CENTER: Final[Point] = Point(x=0.5, y=0.5)


@dataclass(frozen=True)
class Track:
    # One item per tracking sample, None where the subject was not found
    found: tuple[Point | None, ...]
    centers: tuple[Point, ...]

    @property
    def is_lost(self) -> bool:
        return bool(self.found) and all(point is None for point in self.found)


@dataclass(frozen=True)
class Samples:
    """
    Small BGRA frames of a shot, taken at the tracking rate
    """
    width: int
    height: int
    pixels: bytes

    @property
    def frame_size(self) -> int:
        return self.width * self.height * 4

    @property
    def count(self) -> int:
        return len(self.pixels) // self.frame_size

    def get_frame(self, *, index: int) -> Image.Image:
        pixels = self.pixels[index * self.frame_size:(index + 1) * self.frame_size]
        return Image.frombytes("RGB", (self.width, self.height), pixels, "raw", "BGRX")


@dataclass(frozen=True)
class Blob:
    x: float
    y: float
    spread_x: float
    spread_y: float


def read_samples(*, cut: Cut) -> Samples:
    pixels = subprocess.run(
        _get_decoder_command(cut=cut, fps=TRACKING_FPS), check=True, stdout=subprocess.PIPE,
    ).stdout
    return Samples(width=SAMPLE_WIDTH, height=get_sample_height(clip=cut.clip), pixels=pixels)


def track_subject(*, cut: Cut, samples: Samples | None, color: str, tracker: Path) -> Track:
    """
    Follow the subject by hand-made points, by its box or by its color, only the last one needs the samples
    """
    if cut.shot.manual_centers:
        return Track(found=(), centers=tuple(_get_manual_centers(cut=cut)))

    found = (
        _track_object(cut=cut, tracker=tracker) if cut.shot.subject_box
        else _track_color(cut=cut, samples=samples, color=color)
    )
    if all(point is None for point in found):
        return Track(found=tuple(found), centers=(FRAME_CENTER,) * len(found))

    return Track(found=tuple(found), centers=tuple(_smooth(points=_fill_gaps(found=found))))


def _get_decoder_command(*, cut: Cut, fps: int) -> list[str]:
    filters = (
        f"{pick_frames(rate=fps)},scale={SAMPLE_WIDTH}:{get_sample_height(clip=cut.clip)},"
        f"{space_evenly(rate=fps, output_rate=fps)}"
    )
    return [
        "ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "videotoolbox", "-ss", str(cut.shot.start),
        "-t", str(cut.source_seconds), "-i", str(cut.clip.path), "-map", "0:v:0", "-vf", filters,
        "-f", "rawvideo", "-pix_fmt", "bgra", "-",
    ]


def get_sample_height(*, clip: Clip) -> int:
    return round(SAMPLE_WIDTH * clip.height / clip.width / 2) * 2


def _get_manual_centers(*, cut: Cut) -> list[Point]:
    points = cut.shot.manual_centers
    centers = []
    for sample in range(int(cut.source_seconds * TRACKING_FPS) + 1):
        time = min(max(sample / TRACKING_FPS, points[0][0]), points[-1][0])
        before = max(point for point in points if point[0] <= time)
        after = min(point for point in points if point[0] >= time)
        share = (time - before[0]) / (after[0] - before[0]) if after != before else 0.0
        centers.append(Point(x=before[1] + (after[1] - before[1]) * share, y=0.5))
    return centers


def _track_object(*, cut: Cut, tracker: Path) -> list[Point | None]:
    height = get_sample_height(clip=cut.clip)
    decoder = subprocess.Popen(_get_decoder_command(cut=cut, fps=OBJECT_TRACKING_FPS), stdout=subprocess.PIPE)
    tracked = subprocess.run(
        [str(tracker), str(SAMPLE_WIDTH), str(height), *map(str, cut.shot.subject_box)],
        stdin=decoder.stdout, stdout=subprocess.PIPE, text=True,
    )
    decoder.stdout.close()
    if decoder.wait() != 0 or tracked.returncode != 0:
        raise RenderError(f"{cut.label}: tracking failed")

    found = []
    for line in tracked.stdout.splitlines()[::OBJECT_TRACKING_FPS // TRACKING_FPS]:
        x, y, confidence = map(float, line.split())
        found.append(Point(x=x, y=y) if confidence >= MINIMUM_TRACKER_CONFIDENCE else None)
    return found


def _track_color(*, cut: Cut, samples: Samples, color: str) -> list[Point | None]:
    red, green, blue = ImageColor.getrgb(color)[:3]
    if max(red, green, blue) - min(red, green, blue) < MINIMUM_COLORFULNESS:
        raise PlanError(
            f"{cut.label}: {color} is too close to white, grey or black to follow by color, set subject_box"
        )

    hue = Image.new("RGB", (1, 1), (red, green, blue)).convert("HSV").getpixel((0, 0))[0]
    return [
        _find_color_center(frame=samples.get_frame(index=index).reduce(COLOR_REDUCTION), hue=hue)
        for index in range(samples.count)
    ]


def _find_color_center(*, frame: Image.Image, hue: int) -> Point | None:
    hues, saturations, values = frame.convert("HSV").split()
    tolerance = HUE_TOLERANCE_DEGREES * 255 / 360
    similar = hues.point([255 if min((level - hue) % 255, (hue - level) % 255) <= tolerance else 0
                          for level in range(256)])
    colorful = ImageChops.multiply(saturations, values).point(
        [255 if level > MINIMUM_COLORFULNESS else 0 for level in range(256)]
    )
    mask = ImageChops.darker(similar, colorful)
    columns = _get_averages(image=mask, size=(mask.width, 1))
    window = mask.width // 4
    best_start = max(range(mask.width - window + 1), key=lambda start: sum(columns[start:start + window]))
    box = (best_start, 0, best_start + window, mask.height)
    if mask.crop(box).histogram()[255] < MINIMUM_SUBJECT_PIXELS:
        return None

    for _ in range(MAXIMUM_FOCUS_STEPS):
        focused = _focus(mask=mask, box=box)
        if focused == box:
            break
        box = focused
    blob = _measure_blob(mask=mask, box=box)
    return Point(x=blob.x / mask.width, y=blob.y / mask.height)


def _focus(*, mask: Image.Image, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """
    Close in on the dense blob, leaving out scattered pixels of a similar color such as reddish soil
    """
    blob = _measure_blob(mask=mask, box=box)
    reach_x, reach_y = FOCUS_REACH * blob.spread_x + 3, FOCUS_REACH * blob.spread_y + 3
    return (
        max(round(blob.x - reach_x), 0), max(round(blob.y - reach_y), 0),
        min(round(blob.x + reach_x) + 1, mask.width), min(round(blob.y + reach_y) + 1, mask.height),
    )


def _measure_blob(*, mask: Image.Image, box: tuple[int, int, int, int]) -> Blob:
    area = mask.crop(box)
    columns = _get_averages(image=area, size=(area.width, 1))
    rows = _get_averages(image=area, size=(1, area.height))
    x, y = _get_mean_position(weights=columns), _get_mean_position(weights=rows)
    return Blob(
        x=box[0] + x, y=box[1] + y,
        spread_x=_get_spread(weights=columns, center=x), spread_y=_get_spread(weights=rows, center=y),
    )


def _get_averages(*, image: Image.Image, size: tuple[int, int]) -> array.array:
    return array.array("f", image.convert("F").resize(size, Image.Resampling.BOX).tobytes())


def _get_mean_position(*, weights: array.array) -> float:
    return sum(index * weight for index, weight in enumerate(weights)) / sum(weights)


def _get_spread(*, weights: array.array, center: float) -> float:
    return math.sqrt(sum((index - center) ** 2 * weight for index, weight in enumerate(weights)) / sum(weights))


def _fill_gaps(*, found: list[Point | None]) -> list[Point]:
    """
    Move the window evenly between the places where the subject disappears and appears again
    """
    known = [index for index, point in enumerate(found) if point is not None]
    filled = []
    for index in range(len(found)):
        before = max((item for item in known if item <= index), default=known[0])
        after = min((item for item in known if item >= index), default=known[-1])
        share = (index - before) / (after - before) if after > before else 0.0
        first, second = found[before], found[after]
        filled.append(Point(x=first.x + (second.x - first.x) * share, y=first.y + (second.y - first.y) * share))
    return filled


def _smooth(*, points: list[Point]) -> list[Point]:
    smoothed = []
    for index in range(len(points)):
        reach = min(SMOOTHING_RADIUS, index, len(points) - 1 - index)
        nearby = points[index - reach:index + reach + 1]
        smoothed.append(
            Point(x=sum(point.x for point in nearby) / len(nearby), y=sum(point.y for point in nearby) / len(nearby))
        )
    return smoothed
