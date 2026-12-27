import itertools
import subprocess
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw, ImageFont

from clips import Clip
from errors import RenderError
from plan import Reel
from sampling import pick_frames, space_evenly
from timeline import FADE_OUT_SECONDS, OUTPUT_FPS, Cut, Timeline
from tracking import TRACKING_FPS, Point

# Names of ffmpeg's scale filter
SCALE_MATRICES: Final[dict[str, str]] = {
    "bt709": "bt709", "smpte170m": "smpte170m", "bt470bg": "bt470", "bt2020nc": "bt2020",
}


def make_shot(
    *, cut: Cut, centers: tuple[Point, ...], grader: Path, grade_strength: float, work_folder: Path,
) -> Path:
    framing = _build_framing(cut=cut, centers=centers)
    part = work_folder / f"shot_{cut.number:02d}.mp4"
    before = work_folder / f"before_{cut.number:02d}.png"
    middle = cut.source_seconds / 2
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-hwaccel", "videotoolbox", "-ss", str(cut.shot.start + middle),
         "-i", str(cut.clip.path), "-map", "0:v:0",
         "-vf", f"setpts=PTS+{middle}/TB,{framing},{_get_rgb_conversion(clip=cut.clip)},format=rgb24",
         "-frames:v", "1", "-update", "1", str(before)],
        check=True,
    )
    _render_shot(
        cut=cut, framing=framing, grader=grader, grade_strength=grade_strength, reference=before, part=part,
    )
    _check_frame_count(video=part, label=cut.label, expected=cut.frames)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{cut.frames / OUTPUT_FPS / 2:.3f}", "-i", str(part),
         "-vf", "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", "-frames:v", "1", "-update", "1",
         str(work_folder / f"after_{cut.number:02d}.png")],
        check=True,
    )
    print(f"{cut.label}: done")
    return part


def join_reel(*, timeline: Timeline, parts: list[Path], work_folder: Path, output_file: Path) -> None:
    reel = timeline.reel
    concat_list = work_folder / "concat.txt"
    concat_list.write_text("".join(f"file '{part.name}'\n" for part in parts))
    silent = work_folder / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
         "-c", "copy", str(silent)],
        check=True,
    )
    _add_music(
        video=silent, music=reel.music, music_start=timeline.grid.first_beat, duration=timeline.seconds,
        output_file=output_file,
    )
    _check_frame_count(
        video=output_file, label=timeline.reel.name, expected=sum(cut.frames for cut in timeline.cuts),
    )
    _save_comparison(work_folder=work_folder, reel=reel, count=len(parts))
    print(f"{reel.name}: {output_file}")


def get_corners(*, cut: Cut, centers: tuple[Point, ...]) -> list[Point]:
    """
    Upper left corner of the crop window for every tracking sample, in pixels of the clip
    """
    clip, crop = cut.clip, cut.crop
    return [
        Point(
            x=_clamp(value=center.x * clip.width - crop.width / 2, maximum=clip.width - crop.width),
            y=_clamp(
                value=center.y * clip.height - cut.shot.subject_height * crop.height,
                maximum=clip.height - crop.height,
            ),
        )
        for center in centers
    ]


def _build_framing(*, cut: Cut, centers: tuple[Point, ...]) -> str:
    """
    Filters that cut the moving window around the subject out of the source frames
    """
    corners = get_corners(cut=cut, centers=centers)
    x_expression = _build_expression(values=[corner.x for corner in corners])
    y_expression = _build_expression(values=[corner.y for corner in corners])
    return ",".join((
        f"crop={cut.crop.width}:{cut.crop.height}:x='{x_expression}':y='{y_expression}'",
        f"scale={cut.reel.width}:{cut.reel.height}:flags=lanczos",
        "setsar=1",
    ))


def _get_rgb_conversion(*, clip: Clip) -> str:
    matrix = SCALE_MATRICES[clip.color_space]
    color_range = "pc" if clip.is_full_range else "tv"
    return f"scale=in_color_matrix={matrix}:in_range={color_range}"


def _render_shot(
    *, cut: Cut, framing: str, grader: Path, grade_strength: float, reference: Path, part: Path,
) -> None:
    """
    Pipe the framed frames through the grader into the encoder
    """
    shot, reel = cut.shot, cut.reel
    if shot.speed < 1:
        interpolation = f"minterpolate=fps={OUTPUT_FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"
        filters = f"{framing},setpts=PTS/{shot.speed},{interpolation}"
    else:
        rate = OUTPUT_FPS / shot.speed
        filters = f"{pick_frames(rate=rate)},{framing},{space_evenly(rate=rate, output_rate=OUTPUT_FPS)}"
    decoder = subprocess.Popen(
        ["ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "videotoolbox", "-ss", str(shot.start),
         "-t", str(cut.source_seconds + 0.5), "-i", str(cut.clip.path), "-map", "0:v:0",
         "-vf", f"{filters},{_get_rgb_conversion(clip=cut.clip)},format=bgra",
         "-fps_mode", "passthrough", "-frames:v", str(cut.frames), "-f", "rawvideo", "-pix_fmt", "bgra", "-"],
        stdout=subprocess.PIPE,
    )
    grading = subprocess.Popen(
        [str(grader), str(reference), str(grade_strength)],
        stdin=decoder.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    encoder = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra",
         "-s", f"{reel.width}x{reel.height}", "-r", str(OUTPUT_FPS), "-i", "-",
         "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
                "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
         "-c:v", "libx264", "-crf", "19", "-maxrate", "16M", "-bufsize", "32M", "-preset", "medium", str(part)],
        stdin=grading.stdout,
    )
    decoder.stdout.close()
    grading.stdout.close()
    grader_output = grading.stderr.read().decode().strip()
    processes = (("decoder", decoder), ("grader", grading), ("encoder", encoder))
    failed = [name for name, process in processes if process.wait() != 0]
    if failed:
        raise RenderError(f"{cut.label}: {', '.join(failed)} failed. Output of the grader: {grader_output}")


def _build_expression(*, values: list[float]) -> str:
    """
    Piecewise linear function of the ffmpeg frame time through one value per tracking sample

    The terms are added pairwise, because ffmpeg limits how deep an expression may nest.
    """
    terms = [f"{values[0]:.2f}"]
    for index, (previous, current) in enumerate(itertools.pairwise(values)):
        terms.append(f"({current - previous:.2f})*clip((t-{index / TRACKING_FPS:.4f})*{TRACKING_FPS},0,1)")
    while len(terms) > 1:
        terms = [f"({'+'.join(terms[index:index + 2])})" for index in range(0, len(terms), 2)]
    return terms[0]


def _clamp(*, value: float, maximum: float) -> float:
    return min(max(value, 0.0), maximum)


def _check_frame_count(*, video: Path, label: str, expected: int) -> None:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
         "stream=nb_read_packets", "-of", "csv=p=0", str(video)],
        check=True, stdout=subprocess.PIPE, text=True,
    )
    count = int(probe.stdout.strip() or 0)
    if count != expected:
        raise RenderError(f"{label}: {count} frames instead of {expected}, the cuts would miss the beat")


def _add_music(*, video: Path, music: Path, music_start: float, duration: float, output_file: Path) -> None:
    fades = f"afade=t=in:d=0.02,afade=t=out:st={duration - FADE_OUT_SECONDS:.3f}:d={FADE_OUT_SECONDS}"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-ss", f"{music_start:.3f}",
         "-t", str(duration), "-i", str(music), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         "-af", f"{fades},loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
         "-t", str(duration), "-movflags", "+faststart", str(output_file)],
        check=True,
    )


def _save_comparison(*, work_folder: Path, reel: Reel, count: int) -> None:
    numbers = range(1, count + 1, max(count // 5, 1))[:5]
    width, height, label_height = reel.width // 3, reel.height // 3, 44
    font = ImageFont.load_default(26)
    sheet = Image.new("RGB", (width * len(numbers), (height + label_height) * 2), "white")
    draw = ImageDraw.Draw(sheet)
    for row, (prefix, label) in enumerate((("before", "BEFORE"), ("after", "AFTER"))):
        top = row * (height + label_height)
        for column, number in enumerate(numbers):
            draw.text((column * width + 10, top + 8), label, fill="black", font=font)
            with Image.open(work_folder / f"{prefix}_{number:02d}.png") as frame:
                sheet.paste(frame.resize((width - 4, height)), (column * width, top + label_height))

    sheet.save(work_folder / "comparison.jpg", quality=90)
