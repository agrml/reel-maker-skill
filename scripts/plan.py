import dataclasses
import itertools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from PIL import ImageColor

from errors import PlanError

SKILL: Final[Path] = Path(__file__).resolve().parent.parent
SETTINGS_FILE: Final[Path] = SKILL / "settings.json"
# Values of one user, they stay out of the shared repository
LOCAL_SETTINGS_FILE: Final[Path] = SKILL / "settings.local.json"
# Rules in words for the agent, the scripts do not read them
STYLE_KEY: Final[str] = "style"
# Share of the crop height at which the subject is placed, a bit below the middle keeps the horizon in frame
SUBJECT_HEIGHT_IN_CROP: Final[float] = 0.55


@dataclass(frozen=True)
class Shot:
    clip: str
    start: float
    beats: int
    speed: float = 1.0
    zoom: float = 1.0
    subject_height: float = SUBJECT_HEIGHT_IN_CROP
    # Left, top, width, height in shares of the first frame of the shot
    subject_box: tuple[float, ...] = ()
    # (source seconds from shot start, horizontal share of frame) points, used instead of tracking
    manual_centers: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True)
class Reel:
    name: str
    width: int
    height: int
    music: Path
    # Second of the track, the loudest stretch when absent
    music_start: float | None
    # Beats per minute, found by listening when absent
    music_tempo: float | None
    is_cut_to_music: bool
    shots: tuple[Shot, ...]


@dataclass(frozen=True)
class Plan:
    grade_strength: float
    subject_color: str
    reels: tuple[Reel, ...]


def read_plan(*, plan_file: Path, names: list[str] | None) -> Plan:
    settings = _read_settings()
    data = _read_json(file=plan_file)
    misplaced = set(data) - {"reels", "grade_strength", "subject_color"}
    if misplaced:
        raise PlanError(f"{plan_file.name}: {sorted(misplaced)} do not belong next to reels, music goes into each reel")

    if not data.get("reels"):
        raise PlanError(f"{plan_file.name}: no reels in the plan")

    unknown = set(names or []) - set(data["reels"])
    if unknown:
        raise PlanError(f"No such reel in the plan: {', '.join(sorted(unknown))}")

    plan = Plan(
        grade_strength=data.get("grade_strength", settings["grade_strength"]),
        subject_color=data.get("subject_color", settings["subject"]["color"]),
        reels=tuple(
            _read_reel(name=name, data=reel, folder=plan_file.parent)
            for name, reel in data["reels"].items() if names is None or name in names
        ),
    )
    problems = [problem for reel in plan.reels for problem in _find_problems(reel=reel)]
    if not 0 <= plan.grade_strength <= 1:
        problems.append(f"grade_strength is {plan.grade_strength}, it goes from 0 to 1")
    if not _is_color(text=plan.subject_color):
        problems.append(f"subject_color is {plan.subject_color}, write it like #b0203f")
    if problems:
        raise PlanError("\n".join(problems))

    return plan


def _read_settings() -> dict[str, Any]:
    settings = _read_json(file=SETTINGS_FILE)
    if not LOCAL_SETTINGS_FILE.is_file():
        return settings

    unknown = []
    for key, value in _read_json(file=LOCAL_SETTINGS_FILE).items():
        if key != STYLE_KEY and key not in settings:
            unknown.append(key)
        elif isinstance(settings.get(key), dict):
            unknown.extend(f"{key}.{name}" for name in value if name not in settings[key])
            settings[key] = {**settings[key], **value}
        else:
            settings[key] = value
    if unknown:
        raise PlanError(f"{LOCAL_SETTINGS_FILE.name}: {', '.join(unknown)} not known, see {SETTINGS_FILE.name}")

    return settings


def _read_json(*, file: Path) -> dict[str, Any]:
    try:
        return json.loads(file.read_text(), object_pairs_hook=_refuse_repeated_names)
    except FileNotFoundError:
        raise PlanError(f"No file {file}") from None
    except json.JSONDecodeError as error:
        raise PlanError(f"{file}: not valid JSON, {error}") from None


def _refuse_repeated_names(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) < len(pairs):
        names = [name for name, _ in pairs]
        repeated = sorted({name for name in names if names.count(name) > 1})
        raise PlanError(f"The same name twice in the JSON: {', '.join(repeated)}")

    return data


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_color(*, text: str) -> bool:
    try:
        ImageColor.getrgb(text)
    except ValueError:
        return False

    return True


def _read_reel(*, name: str, data: dict[str, Any], folder: Path) -> Reel:
    _check_fields(owner=name, data=data, kind=Reel, required={"width", "height", "music", "shots"})
    _check_numbers(owner=name, data=data, names=("width", "height", "music_start", "music_tempo"))
    shots = []
    for number, item in enumerate(data["shots"], start=1):
        owner = f"{name}, shot {number}"
        _check_fields(owner=owner, data=item, kind=Shot, required={"clip", "start", "beats"})
        _check_numbers(owner=owner, data=item, names=("start", "beats", "speed", "zoom", "subject_height"))
        if not all(map(_is_number, item.get("subject_box", ()))):
            raise PlanError(f"{owner}: subject_box is four numbers, [left, top, width, height]")

        if not all(len(point) == 2 and all(map(_is_number, point)) for point in item.get("manual_centers", ())):
            raise PlanError(f"{owner}: manual_centers is a list of pairs, [[seconds, share of the frame width], ...]")

        shots.append(Shot(**{
            **item,
            "subject_box": tuple(item.get("subject_box", ())),
            "manual_centers": tuple((seconds, share) for seconds, share in item.get("manual_centers", ())),
        }))
    return Reel(
        name=name, width=data["width"], height=data["height"], music=folder / Path(data["music"]).expanduser(),
        music_start=data.get("music_start"), music_tempo=data.get("music_tempo"),
        is_cut_to_music=data.get("is_cut_to_music", True), shots=tuple(shots),
    )


def _check_fields(*, owner: str, data: dict[str, Any], kind: type, required: set[str]) -> None:
    unknown = set(data) - {field.name for field in dataclasses.fields(kind)}
    absent = required - set(data)
    if unknown or absent:
        raise PlanError(f"{owner}: unknown fields {sorted(unknown)}, missing fields {sorted(absent)}")


def _check_numbers(*, owner: str, data: dict[str, Any], names: tuple[str, ...]) -> None:
    wrong = [name for name in names if data.get(name) is not None and not _is_number(data[name])]
    if wrong:
        raise PlanError(f"{owner}: {', '.join(wrong)} must be a number, without quotes")


def _find_problems(*, reel: Reel) -> list[str]:
    checks = [
        (Path(reel.name).name != reel.name, "the name of a reel becomes a file name, so no slashes"),
        (not reel.shots, "no shots"),
        (not reel.music.is_file(), f"no music at {reel.music}"),
        (reel.music_start is not None and reel.music_start < 0, f"music_start is {reel.music_start}"),
        (reel.music_tempo is not None and reel.music_tempo <= 0, f"music_tempo is {reel.music_tempo}"),
        (reel.width % 2 != 0 or reel.height % 2 != 0, "width and height must be even"),
    ]
    for number, shot in enumerate(reel.shots, start=1):
        times = [seconds for seconds, _ in shot.manual_centers]
        checks.extend((is_broken, f"shot {number} ({shot.clip}): {problem}") for is_broken, problem in (
            (shot.start < 0, f"start is {shot.start}"),
            (not isinstance(shot.beats, int) or shot.beats < 1, f"beats is {shot.beats}, a whole number from 1"),
            (shot.speed <= 0, f"speed is {shot.speed}"),
            (shot.zoom < 1, f"zoom is {shot.zoom}, 1.0 is already the widest crop"),
            (not 0 <= shot.subject_height <= 1, f"subject_height is {shot.subject_height}, it goes from 0 to 1"),
            (bool(shot.subject_box and shot.manual_centers), "give subject_box or manual_centers, not both"),
            (
                bool(shot.subject_box) and not _is_box_inside_frame(box=shot.subject_box),
                "subject_box is [left, top, width, height] in shares of the frame, from 0 to 1",
            ),
            (
                any(later <= earlier for earlier, later in itertools.pairwise(times)),
                "the seconds in manual_centers must grow",
            ),
            (
                any(not 0 <= share <= 1 for _, share in shot.manual_centers),
                "positions in manual_centers are shares of the frame width, from 0 to 1",
            ),
        ))
    return [f"{reel.name}, {problem}" for is_broken, problem in checks if is_broken]


def _is_box_inside_frame(*, box: tuple[float, ...]) -> bool:
    if len(box) != 4:
        return False

    left, top, width, height = box
    return left >= 0 and top >= 0 and width > 0 and height > 0 and left + width <= 1 and top + height <= 1
