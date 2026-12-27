from dataclasses import dataclass
from typing import Final

from clips import Clip
from errors import PlanError
from music import LONGEST_BEAT_SECONDS, BeatGrid, find_beats, find_loudest_start, get_audio_duration
from plan import Reel, Shot

OUTPUT_FPS: Final[int] = 30
# Slow motion is interpolated from the source frames that follow
SLOW_MOTION_MARGIN_SECONDS: Final[float] = 0.25
# The last frame of a clip starts one frame before the clip ends, plus rounding
END_MARGIN_FRAMES: Final[float] = 1.2
# For a clip that does not tell its frame rate
SLOWEST_FRAME_RATE: Final[float] = 15
# Beat length of the reels that are not cut to the music
FIXED_BEAT_SECONDS: Final[float] = 0.5
MINIMUM_MUSIC_SECONDS: Final[float] = 10
FADE_OUT_SECONDS: Final[float] = 1.5


@dataclass(frozen=True)
class CropSize:
    width: int
    height: int


@dataclass(frozen=True)
class Cut:
    """
    A shot at its place in the reel
    """
    reel: Reel
    number: int
    shot: Shot
    clip: Clip
    first_frame: int
    frames: int

    @property
    def source_seconds(self) -> float:
        return self.frames / OUTPUT_FPS * self.shot.speed

    @property
    def end(self) -> float:
        return self.shot.start + self.source_seconds

    @property
    def label(self) -> str:
        return f"{self.reel.name}, shot {self.number} ({self.shot.clip} {self.shot.start:g}-{self.end:.2f})"

    @property
    def crop(self) -> CropSize:
        base_width = min(self.clip.width, self.clip.height * self.reel.width / self.reel.height)
        width = int(base_width / self.shot.zoom) // 2 * 2
        return CropSize(width=width, height=int(width * self.reel.height / self.reel.width) // 2 * 2)


@dataclass(frozen=True)
class Timeline:
    reel: Reel
    grid: BeatGrid
    cuts: tuple[Cut, ...]

    @property
    def seconds(self) -> float:
        return sum(cut.frames for cut in self.cuts) / OUTPUT_FPS


def lay_out(*, reel: Reel, clips: dict[str, Clip]) -> Timeline:
    beats = sum(shot.beats for shot in reel.shots)
    music_duration = get_audio_duration(source=reel.music)
    start = reel.music_start
    if start is None:
        start = find_loudest_start(music=reel.music, seconds=beats * FIXED_BEAT_SECONDS + LONGEST_BEAT_SECONDS)
    if music_duration - start < MINIMUM_MUSIC_SECONDS:
        raise PlanError(f"{reel.name}: the track lasts {music_duration:.1f} s, too short to start at {start:g} s")

    grid = _get_grid(reel=reel, start=start, beats=beats)
    if reel.music_start is None and grid.period > FIXED_BEAT_SECONDS:
        # A slow track needs a longer stretch than the one looked for
        start = find_loudest_start(music=reel.music, seconds=beats * grid.period + LONGEST_BEAT_SECONDS)
        grid = _get_grid(reel=reel, start=start, beats=beats)
    timeline = Timeline(reel=reel, grid=grid, cuts=_get_cuts(reel=reel, period=grid.period, clips=clips))
    if grid.first_beat + timeline.seconds > music_duration:
        raise PlanError(
            f"{reel.name}: the reel lasts {timeline.seconds:.1f} s, the track has "
            f"{music_duration - grid.first_beat:.1f} s left from {grid.first_beat:.1f} s. "
            "Take an earlier music_start or a shorter reel"
        )

    if timeline.seconds <= FADE_OUT_SECONDS:
        raise PlanError(f"{reel.name}: {timeline.seconds:.1f} s is too short for a reel")

    return timeline


def _get_grid(*, reel: Reel, start: float, beats: int) -> BeatGrid:
    if not reel.is_cut_to_music:
        return BeatGrid(period=FIXED_BEAT_SECONDS, first_beat=start)

    return find_beats(music=reel.music, start=start, duration=beats * FIXED_BEAT_SECONDS, tempo=reel.music_tempo)


def _get_cuts(*, reel: Reel, period: float, clips: dict[str, Clip]) -> tuple[Cut, ...]:
    """
    Frame counts come from the running beat number, so rounding never drifts away from the music
    """
    cuts, problems = [], []
    beats = 0
    for number, shot in enumerate(reel.shots, start=1):
        first_frame = round(beats * period * OUTPUT_FPS)
        beats += shot.beats
        cut = Cut(
            reel=reel, number=number, shot=shot, clip=clips[shot.clip], first_frame=first_frame,
            frames=round(beats * period * OUTPUT_FPS) - first_frame,
        )
        cuts.append(cut)
        rate = cut.clip.frames_per_second or SLOWEST_FRAME_RATE
        needed = cut.end + (SLOW_MOTION_MARGIN_SECONDS if shot.speed < 1 else END_MARGIN_FRAMES / rate)
        if needed > cut.clip.duration:
            problems.append(f"{cut.label}: needs the clip up to {needed:.2f} s, it lasts {cut.clip.duration:.2f} s")
        if shot.manual_centers and shot.manual_centers[0][0] >= cut.source_seconds:
            problems.append(f"{cut.label}: manual_centers begin after the shot ends, count from the start of the shot")
        if reel.width > reel.height and cut.clip.is_vertical:
            problems.append(f"{cut.label}: the clip is vertical, a horizontal reel takes horizontal clips only")
    if problems:
        raise PlanError("\n".join(problems))

    return tuple(cuts)
