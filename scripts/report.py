import math
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw, ImageFont

from plan import Reel
from render import get_corners
from timeline import OUTPUT_FPS, Cut, Timeline
from tracking import Samples, Track

# A slower subject is parked, or drives straight towards the camera or away from it
MINIMUM_PACE: Final[float] = 0.05
# Within one reel, and between the reels
MAXIMUM_SHOT_RATIO: Final[float] = 3.5
MAXIMUM_REEL_RATIO: Final[float] = 1.25
OUTPUT_LOOKS_SMOOTH_FROM: Final[float] = 0.95
NOTICEABLE_ENLARGEMENT: Final[float] = 1.5
# Shares of a shot at which the framing sheet shows it
SHEET_MOMENTS: Final[tuple[float, ...]] = (0, 0.33, 0.67, 1)
TILE_LONG_EDGE: Final[int] = 190
LABEL_HEIGHT: Final[int] = 18
GAP: Final[int] = 4


@dataclass(frozen=True)
class Followed:
    track: Track
    # Speed of the subject over the ground, None when it could not be measured
    pace: float | None
    # What the crop shows, for the framing sheet
    tiles: tuple[Image.Image, ...]


def describe(*, timeline: Timeline, followed: dict[Cut, Followed]) -> str:
    """
    One line per shot: its time in the reel, its source, how well the subject was followed and how fast it goes
    """
    typical = _get_typical_pace(timeline=timeline, followed=followed)
    pace_summary = "nothing drives across the frame" if typical is None else f"typical speed {typical:.2f}"
    grid, reel = timeline.grid, timeline.reel
    lines = [
        f"{reel.name}: {timeline.seconds:.1f} s, {60 / grid.period:.1f} bpm, a beat is {grid.period:.3f} s, "
        f"{reel.music.name} from {grid.first_beat:.2f} s, {pace_summary}"
    ]
    for cut in timeline.cuts:
        notes = [
            f"{cut.shot.clip} {cut.shot.start:g}-{cut.end:.2f} x{cut.shot.speed:g}",
            _describe_track(track=followed[cut].track), _describe_pace(pace=followed[cut].pace, typical=typical),
            *_get_picture_warnings(cut=cut),
        ]
        start, end = cut.first_frame / OUTPUT_FPS, (cut.first_frame + cut.frames) / OUTPUT_FPS
        lines.append(f"  shot {cut.number}, {start:.1f}-{end:.1f} s: {', '.join(note for note in notes if note)}")
    return "\n".join(lines)


def compare_paces(*, timelines: list[Timeline], followed: dict[Cut, Followed]) -> str:
    paces = {timeline.reel.name: _get_typical_pace(timeline=timeline, followed=followed) for timeline in timelines}
    known = {name: pace for name, pace in paces.items() if pace is not None}
    if not known:
        return "Speed of the reels: not measured"

    middle = statistics.median(known.values())
    parts = []
    for name, pace in known.items():
        verdict = ""
        if pace > middle * MAXIMUM_REEL_RATIO:
            verdict = " FASTER than the others"
        elif pace < middle / MAXIMUM_REEL_RATIO:
            verdict = " SLOWER than the others"
        parts.append(f"{name} {pace:.2f}{verdict}")
    return f"Speed of the reels: {', '.join(parts)}"


def cut_tiles(*, cut: Cut, track: Track, samples: Samples) -> tuple[Image.Image, ...]:
    """
    A few moments of the shot as the crop will show them
    """
    corners = get_corners(cut=cut, centers=track.centers)
    scale = samples.width / cut.clip.width
    last = min(len(corners), samples.count) - 1
    tiles = []
    for moment in SHEET_MOMENTS:
        index = round(last * moment)
        left, top = corners[index].x * scale, corners[index].y * scale
        box = (
            left, top,
            min(left + cut.crop.width * scale, samples.width), min(top + cut.crop.height * scale, samples.height),
        )
        tiles.append(samples.get_frame(index=index).resize(_get_tile_size(reel=cut.reel), box=box))
    return tuple(tiles)


def save_framing_sheet(*, timeline: Timeline, followed: dict[Cut, Followed], file: Path) -> Path:
    """
    Four moments of every shot as the crop will show them, labelled with the number of the shot and the reel time
    """
    width, height = _get_tile_size(reel=timeline.reel)
    shots_per_row = 3 if height > width else 2
    rows = -(-len(timeline.cuts) // shots_per_row)
    shot_width, row_height = len(SHEET_MOMENTS) * width + GAP * 3, height + LABEL_HEIGHT + GAP
    sheet = Image.new("RGB", (shots_per_row * shot_width, rows * row_height), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(14)
    for index, cut in enumerate(timeline.cuts):
        left, top = index % shots_per_row * shot_width, index // shots_per_row * row_height
        draw.text((left, top), f"shot {cut.number}, from {cut.first_frame / OUTPUT_FPS:.1f} s", fill="black", font=font)
        for column, tile in enumerate(followed[cut].tiles):
            sheet.paste(tile, (left + column * width, top + LABEL_HEIGHT))

    sheet.save(file, quality=90)
    return file


def _get_tile_size(*, reel: Reel) -> tuple[int, int]:
    scale = TILE_LONG_EDGE / max(reel.width, reel.height)
    return round(reel.width * scale), round(reel.height * scale)


def _get_typical_pace(*, timeline: Timeline, followed: dict[Cut, Followed]) -> float | None:
    paces = [followed[cut].pace for cut in timeline.cuts]
    moving = [pace for pace in paces if pace is not None and pace >= MINIMUM_PACE]
    return statistics.median(moving) if moving else None


def _describe_track(*, track: Track) -> str:
    if track.is_lost:
        return "SUBJECT NOT FOUND, set subject_box or manual_centers"
    if not track.found:
        return "placed by hand"

    return f"followed in {sum(point is not None for point in track.found)} of {len(track.found)} frames"


def _describe_pace(*, pace: float | None, typical: float | None) -> str:
    if pace is None:
        return "speed not measured"
    if pace < MINIMUM_PACE or typical is None:
        return "hardly moves across the frame"

    verdict = ""
    if pace > typical * MAXIMUM_SHOT_RATIO:
        verdict = ", MUCH FASTER than the other shots"
    elif pace < typical / MAXIMUM_SHOT_RATIO:
        verdict = ", MUCH SLOWER than the other shots"
    return f"speed {pace:.2f}{verdict}"


def _get_picture_warnings(*, cut: Cut) -> list[str]:
    warnings = []
    enlargement = cut.reel.width / cut.crop.width
    if enlargement > NOTICEABLE_ENLARGEMENT:
        warnings.append(f"enlarged {enlargement:.1f} times, will look soft")
    rate = cut.clip.frames_per_second
    if rate is not None and cut.shot.speed >= 1 and rate * cut.shot.speed < OUTPUT_FPS * OUTPUT_LOOKS_SMOOTH_FROM:
        smooth_from = math.ceil(OUTPUT_FPS / rate * 10) / 10
        warnings.append(f"a clip of {rate:.0f} frames a second, smooth from speed {smooth_from:g}")
    return warnings
