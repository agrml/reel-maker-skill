"""
Put clips next to a map on which a dot follows the GPS track, matched by the time of recording

Usage: python3 -B make_route_video.py <footage folder> <track.gpx, .kml or .kmz> <work folder> <output.mp4>
    [--speed 5] [--size 2160x1920] [--map satellite] [--filmed-part] [--clock-shift HOURS] [--skip NAME]...
    [--music FILE] [--music-start SECONDS] [--check]
"""

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from environment import check_environment

check_environment()

from recordings import Recording, read_recording  # noqa: E402
from track import Track, read_track  # noqa: E402

from clips import Clip, find_videos, probe_clip  # noqa: E402
from errors import ClipError, PlanError, RenderError  # noqa: E402
from music import get_audio_duration  # noqa: E402
from render import add_music, get_rgb_conversion  # noqa: E402
from sampling import pick_frames, space_evenly  # noqa: E402
from swift_programs import compile_program  # noqa: E402
from timeline import END_MARGIN_FRAMES, OUTPUT_FPS, SLOWEST_FRAME_RATE  # noqa: E402

MAP_STYLES: Final[tuple[str, ...]] = ("satellite", "standard")
PARALLEL_CLIPS: Final[int] = max((os.cpu_count() or 4) // 4, 2)
PARALLEL_CONVERSIONS: Final[int] = 2
# A clip may start a little before the track is switched on, or end after it
TOLERANCE_SECONDS: Final[float] = 60
# The dot hurries over the road between two clips while the next one begins
GLIDE_FRAMES: Final[int] = 15
SHORTEST_PART_FRAMES: Final[int] = 10
LARGEST_CLOCK_SHIFT_HOURS: Final[int] = 14


@dataclass(frozen=True)
class Size:
    width: int
    height: int


@dataclass(frozen=True)
class Layout:
    """
    Two equal panels, next to each other on a wide canvas and one above the other on a tall one
    """
    canvas: Size
    panel: Size
    stacking: str


@dataclass(frozen=True)
class Part:
    recording: Recording
    frames: int

    @property
    def seconds(self) -> float:
        return self.frames / OUTPUT_FPS


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("footage_folder", type=Path)
    parser.add_argument("track_file", type=Path)
    parser.add_argument("work_folder", type=Path)
    parser.add_argument("output_file", type=Path)
    parser.add_argument("--speed", type=float, default=5, help="how many times faster than real time")
    parser.add_argument("--size", type=_parse_size, default=Size(width=2160, height=1920), help="like 1080x1920")
    parser.add_argument("--map", choices=MAP_STYLES, default=MAP_STYLES[0])
    parser.add_argument("--filmed-part", action="store_true", help="show the track from the first clip to the last")
    parser.add_argument("--clock-shift", type=float, default=0, help="hours to add to the clock of the camera")
    parser.add_argument("--skip", action="append", default=[], help="file name of a clip to leave out")
    parser.add_argument("--music", type=Path)
    parser.add_argument("--music-start", type=float, default=0)
    parser.add_argument("--check", action="store_true", help="match the clips and draw the map, render nothing")
    arguments = parser.parse_args()
    try:
        _run(arguments=arguments)
    except (PlanError, ClipError, RenderError) as error:
        sys.exit(str(error))


def _run(*, arguments: argparse.Namespace) -> None:
    if arguments.speed < 1:
        raise PlanError(f"--speed is {arguments.speed:g}, it goes from 1")

    layout = _get_layout(canvas=arguments.size)
    track = read_track(file=arguments.track_file)
    recordings = sorted(
        (
            read_recording(path=path, clock_shift_hours=arguments.clock_shift)
            for path in find_videos(paths=[arguments.footage_folder]) if path.name not in arguments.skip
        ),
        key=lambda recording: recording.start,
    )
    parts = _match(recordings=recordings, track=track, speed=arguments.speed)
    seconds = sum(part.seconds for part in parts)
    if arguments.music and get_audio_duration(source=arguments.music) - arguments.music_start < seconds:
        raise PlanError(f"The video lasts {seconds:.0f} s, {arguments.music.name} is too short for it")

    if arguments.filmed_part:
        track = track.cut(
            start=parts[0].recording.start,
            end=max(part.recording.start + part.recording.clip.duration for part in parts),
        )
    arguments.work_folder.mkdir(parents=True, exist_ok=True)
    drawer = compile_program(
        source=Path(__file__).resolve().parent / "draw_route.swift", folder=arguments.work_folder,
    )
    task = {
        "width": layout.panel.width, "height": layout.panel.height, "style": arguments.map,
        "points": [[point.latitude, point.longitude] for point in track.points],
    }
    if arguments.check:
        overview = arguments.work_folder / "overview.png"
        starts = [track.find_position(time=part.recording.start) for part in parts]
        _draw_overview(task={**task, "positions": [0], "marks": starts}, drawer=drawer, file=overview)
        print(f"The video will last {seconds:.0f} s, nothing is rendered yet. Where the clips begin: {overview}")
        return

    positions = _get_positions(parts=parts, track=track, speed=arguments.speed)
    videos = _render_parts(parts=parts, panel=layout.panel, speed=arguments.speed, work_folder=arguments.work_folder)
    arguments.output_file.parent.mkdir(parents=True, exist_ok=True)
    silent = arguments.work_folder / "silent.mp4" if arguments.music else arguments.output_file
    _join(
        videos=videos, task={**task, "positions": positions, "marks": []}, layout=layout, drawer=drawer,
        work_folder=arguments.work_folder, output_file=silent,
    )
    if arguments.music:
        add_music(
            video=silent, music=arguments.music, music_start=arguments.music_start, duration=seconds,
            output_file=arguments.output_file,
        )
    print(f"{arguments.output_file}: {seconds:.0f} s, {layout.canvas.width}x{layout.canvas.height}")


def _parse_size(text: str) -> Size:
    try:
        width, height = map(int, text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text} is no size, write it like 1080x1920") from None

    return Size(width=width, height=height)


def _get_layout(*, canvas: Size) -> Layout:
    is_wide = canvas.width >= canvas.height
    panel = (
        Size(width=canvas.width // 2, height=canvas.height) if is_wide
        else Size(width=canvas.width, height=canvas.height // 2)
    )
    if any(length % 2 != 0 for length in (canvas.width, canvas.height, panel.width, panel.height)):
        raise PlanError(f"--size {canvas.width}x{canvas.height}: take even numbers whose longer half is even too")

    return Layout(canvas=canvas, panel=panel, stacking="hstack" if is_wide else "vstack")


def _match(*, recordings: list[Recording], track: Track, speed: float) -> list[Part]:
    """
    Print every clip with its place on the track, and keep those that have one
    """
    kilometers = track.measure_kilometers()
    print(f"Track: {_format(track.start)} to {_format(track.end)} UTC, {kilometers[-1]:.1f} km")
    parts = []
    has_short_clips = False
    for recording in recordings:
        name = recording.clip.path.name
        if not _is_on_track(recording=recording, track=track, shift_hours=0):
            print(f"  {_format(recording.start)} {name}: LEFT OUT, recorded outside the time of the track")
            continue

        margin = END_MARGIN_FRAMES / (recording.clip.frames_per_second or SLOWEST_FRAME_RATE)
        part = Part(recording=recording, frames=int((recording.clip.duration - margin) / speed * OUTPUT_FPS))
        if part.frames < SHORTEST_PART_FRAMES:
            print(f"  {_format(recording.start)} {name}: LEFT OUT, too short at speed {speed:g}")
            has_short_clips = True
            continue

        parts.append(part)
        distance = kilometers[int(track.find_position(time=recording.start))]
        hdr = ", HDR, will be converted" if recording.clip.is_hdr else ""
        print(f"  {len(parts)}. {_format(recording.start)} {name}: at {distance:.1f} km, {part.seconds:.1f} s{hdr}")
    if not parts and has_short_clips:
        raise PlanError(f"The clips are too short for speed {speed:g}, take a lower one")

    if not parts:
        raise PlanError(f"No clip was recorded during the track. {_suggest_shift(recordings=recordings, track=track)}")

    return parts


def _is_on_track(*, recording: Recording, track: Track, shift_hours: int) -> bool:
    start = recording.start + shift_hours * 60 * 60
    return track.start - TOLERANCE_SECONDS <= start and start + recording.clip.duration <= track.end + TOLERANCE_SECONDS


def _suggest_shift(*, recordings: list[Recording], track: Track) -> str:
    """
    A camera without a time zone is usually wrong by whole hours
    """
    counts = {
        hours: sum(_is_on_track(recording=recording, track=track, shift_hours=hours) for recording in recordings)
        for hours in range(-LARGEST_CLOCK_SHIFT_HOURS, LARGEST_CLOCK_SHIFT_HOURS + 1)
    }
    best = max(counts, key=lambda hours: counts[hours])
    if counts[best] == 0:
        return "Does the track belong to these clips?"

    return f"With --clock-shift {best} the time of {counts[best]} of {len(recordings)} clips would fit"


def _format(time: float) -> str:
    return datetime.fromtimestamp(time, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _get_positions(*, parts: list[Part], track: Track, speed: float) -> list[float]:
    """
    Place of the dot on the track for every frame of the video
    """
    positions: list[float] = []
    for part in parts:
        own = [
            track.find_position(time=part.recording.start + frame * speed / OUTPUT_FPS) for frame in range(part.frames)
        ]
        if positions:
            before = positions[-1]
            for frame in range(min(GLIDE_FRAMES, part.frames)):
                share = (frame + 1) / GLIDE_FRAMES
                eased = share * share * (3 - 2 * share)
                own[frame] = before + (own[frame] - before) * eased
        positions.extend(own)
    return positions


def _render_parts(*, parts: list[Part], panel: Size, speed: float, work_folder: Path) -> list[Path]:
    clips = [part.recording.clip for part in parts]
    with ThreadPoolExecutor(max_workers=PARALLEL_CONVERSIONS) as pool:
        plain = list(pool.map(lambda clip: _get_plain_clip(clip=clip, folder=work_folder / "plain"), clips))
    videos = [work_folder / f"part_{number:03d}.mp4" for number in range(1, len(parts) + 1)]
    with ThreadPoolExecutor(max_workers=PARALLEL_CLIPS) as pool:
        list(pool.map(
            lambda clip, part, video: _render_part(
                clip=clip, frames=part.frames, panel=panel, speed=speed, output_file=video,
            ),
            plain, parts, videos,
        ))
    return videos


def _get_plain_clip(*, clip: Clip, folder: Path) -> Clip:
    """
    The clip itself, or for HDR a copy that Apple's converter made with normal colors
    """
    if not clip.is_hdr:
        return clip

    folder.mkdir(exist_ok=True)
    copy = folder / f"{clip.path.stem}.mov"
    if not copy.exists():
        unfinished = folder / f"{clip.path.stem}.unfinished.mov"
        unfinished.unlink(missing_ok=True)
        converted = subprocess.run(
            ["avconvert", "--source", str(clip.path), "--output", str(unfinished), "--preset", "PresetHighestQuality"],
            capture_output=True, text=True,
        )
        if converted.returncode != 0:
            raise RenderError(f"{clip.path.name}: converting from HDR failed. {converted.stderr.strip()}")

        unfinished.rename(copy)
    return probe_clip(path=copy)


def _render_part(*, clip: Clip, frames: int, panel: Size, speed: float, output_file: Path) -> None:
    rate = OUTPUT_FPS / speed
    filters = ",".join((
        pick_frames(rate=rate),
        f"scale={panel.width}:{panel.height}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={panel.width}:{panel.height}", "setsar=1", get_rgb_conversion(clip=clip), "format=rgb24",
        "scale=out_color_matrix=bt709:out_range=tv", "format=yuv420p", space_evenly(rate=rate, output_rate=OUTPUT_FPS),
    ))
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-hwaccel", "videotoolbox", "-i", str(clip.path), "-map", "0:v:0",
         "-vf", filters, "-frames:v", str(frames), "-c:v", "libx264", "-crf", "16", "-preset", "fast",
         str(output_file)],
        check=True,
    )


def _join(
    *, videos: list[Path], task: dict, layout: Layout, drawer: Path, work_folder: Path, output_file: Path,
) -> None:
    task_file, list_file = work_folder / "map.json", work_folder / "parts.txt"
    task_file.write_text(json.dumps(task))
    list_file.write_text("".join(f"file '{video.name}'\n" for video in videos))
    drawing = subprocess.Popen([str(drawer), str(task_file)], stdout=subprocess.PIPE)
    joined = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", str(list_file),
         "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{layout.panel.width}x{layout.panel.height}",
         "-r", str(OUTPUT_FPS), "-i", "-", "-filter_complex",
         f"[1:v]scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[map];[0:v][map]{layout.stacking}=shortest=1,"
         "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
         "-c:v", "libx264", "-crf", "19", "-maxrate", "24M", "-bufsize", "48M", "-preset", "medium",
         "-movflags", "+faststart", str(output_file)],
        stdin=drawing.stdout,
    )
    drawing.stdout.close()
    if drawing.wait() != 0 or joined.returncode != 0:
        raise RenderError("The map could not be put next to the clips")


def _draw_overview(*, task: dict, drawer: Path, file: Path) -> None:
    task_file = file.with_suffix(".json")
    task_file.write_text(json.dumps(task))
    drawn = subprocess.run([str(drawer), str(task_file)], stdout=subprocess.PIPE)
    if drawn.returncode != 0:
        raise RenderError("The map could not be drawn")

    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{task['width']}x{task['height']}",
         "-i", "-", "-frames:v", "1", "-update", "1", str(file)],
        input=drawn.stdout, check=True,
    )


if __name__ == "__main__":
    main()
