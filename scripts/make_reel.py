"""
Check the plan of one or more reels, follow the subject of each shot with the crop window, grade the shots with Apple
auto adjustments, join them and add the music

Usage: python3 -B make_reel.py <footage folder> <plan.json> <work folder> <output folder> [--reel NAME]... [--check]
"""

import argparse
import os
import subprocess
import sys
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from environment import check_environment

check_environment()

from clips import Clip, probe_plain_clip  # noqa: E402
from errors import ClipError, PlanError, RenderError, SubjectNotFoundError  # noqa: E402
from pace import measure_pace, read_ground  # noqa: E402
from plan import Plan, read_plan  # noqa: E402
from render import join_reel, make_shot  # noqa: E402
from report import Followed, compare_paces, cut_tiles, describe, save_framing_sheet  # noqa: E402
from timeline import Cut, Timeline, lay_out  # noqa: E402
from tracking import read_samples, track_subject  # noqa: E402

# Every shot also keeps the encoder busy on several cores
PARALLEL_SHOTS: Final[int] = max((os.cpu_count() or 4) // 2, 2)
SCRIPTS: Final[Path] = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Tools:
    grader: Path
    tracker: Path
    aligner: Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("footage_folder", type=Path)
    parser.add_argument("plan_file", type=Path)
    parser.add_argument("work_folder", type=Path)
    parser.add_argument("output_folder", type=Path)
    parser.add_argument("--reel", action="append", help="handle only this reel, can be repeated")
    parser.add_argument("--check", action="store_true", help="check the plan and the framing, render nothing")
    arguments = parser.parse_args()
    try:
        plan = read_plan(plan_file=arguments.plan_file, names=arguments.reel)
        clips = _probe_clips(plan=plan, footage_folder=arguments.footage_folder)
        timelines = _collect(items=plan.reels, action=lambda reel: lay_out(reel=reel, clips=clips))
        tools = _compile_tools(folder=arguments.work_folder)
        cuts = [cut for timeline in timelines for cut in timeline.cuts]
        follow = _follow_and_measure if arguments.check else _follow
        followed = dict(zip(cuts, _collect(
            items=cuts,
            action=lambda cut: follow(cut=cut, color=plan.subject_color, tools=tools),
            cost=_estimate_cost,
        ), strict=True))
        if arguments.check:
            _check(timelines=timelines, followed=followed, work_folder=arguments.work_folder)
        else:
            _render(
                timelines=timelines, followed=followed, grader=tools.grader, grade_strength=plan.grade_strength,
                work_folder=arguments.work_folder, output_folder=arguments.output_folder,
            )
    except (PlanError, ClipError, RenderError) as error:
        sys.exit(str(error))


def _collect(
    *, items: Iterable[Any], action: Callable[[Any], Any], cost: Callable[[Any], float] = lambda item: 0,
) -> list[Any]:
    """
    Run the action on all items in parallel, the costly ones first, and report every problem of the plan at once
    """
    items = list(items)
    futures = {}
    problems = []
    with ThreadPoolExecutor(max_workers=PARALLEL_SHOTS) as pool:
        for index in sorted(range(len(items)), key=lambda index: -cost(items[index])):
            futures[index] = pool.submit(action, items[index])
        results = []
        for index in range(len(items)):
            try:
                results.append(futures[index].result())
            except (PlanError, ClipError, SubjectNotFoundError) as error:
                problems.append(str(error))
    if problems:
        raise PlanError("\n".join(problems))

    return results


def _estimate_cost(cut: Cut) -> float:
    interpolation = 10 if cut.shot.speed < 1 else 1
    return cut.source_seconds * interpolation


def _probe_clips(*, plan: Plan, footage_folder: Path) -> dict[str, Clip]:
    names = sorted({shot.clip for reel in plan.reels for shot in reel.shots})
    clips = _collect(items=names, action=lambda name: probe_plain_clip(path=footage_folder / name))
    return dict(zip(names, clips, strict=True))


def _compile_tools(*, folder: Path) -> Tools:
    folder.mkdir(parents=True, exist_ok=True)
    names = ("apple_grade", "track_subject", "align_background")
    grader, tracker, aligner = _collect(items=names, action=lambda name: _compile(name=name, folder=folder))
    return Tools(grader=grader, tracker=tracker, aligner=aligner)


def _compile(*, name: str, folder: Path) -> Path:
    source, program = SCRIPTS / f"{name}.swift", folder / name
    if not program.exists() or program.stat().st_mtime < source.stat().st_mtime:
        compiled = subprocess.run(
            ["swiftc", "-O", "-o", str(program), str(source)], stderr=subprocess.PIPE, text=True,
        )
        if compiled.returncode != 0:
            raise RenderError(f"Apple's Swift compiler could not build {source.name}:\n{compiled.stderr.strip()}")

    return program


def _follow(*, cut: Cut, color: str, tools: Tools) -> Followed:
    is_by_color = not cut.shot.subject_box and not cut.shot.manual_centers
    track = track_subject(
        cut=cut, samples=read_samples(cut=cut) if is_by_color else None, color=color, tracker=tools.tracker,
    )
    if track.is_lost:
        raise SubjectNotFoundError(f"{cut.label}: the subject was not found, set subject_box or manual_centers")

    return Followed(track=track, pace=None, tiles=())


def _follow_and_measure(*, cut: Cut, color: str, tools: Tools) -> Followed:
    ground = read_ground(cut=cut, aligner=tools.aligner)
    track = track_subject(cut=cut, samples=ground.samples, color=color, tracker=tools.tracker)
    return Followed(
        track=track, pace=None if track.is_lost else measure_pace(cut=cut, track=track, ground=ground),
        tiles=cut_tiles(cut=cut, track=track, samples=ground.samples),
    )


def _empty_folder(*, folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    for pattern in ("shot_*.mp4", "before_*.png", "after_*.png"):
        for leftover in folder.glob(pattern):
            leftover.unlink()


def _check(*, timelines: list[Timeline], followed: dict[Cut, Followed], work_folder: Path) -> None:
    for timeline in timelines:
        folder = work_folder / timeline.reel.name
        folder.mkdir(exist_ok=True)
        print(describe(timeline=timeline, followed=followed))
        print(f"  framing: {save_framing_sheet(timeline=timeline, followed=followed, file=folder / 'framing.jpg')}")
    print(compare_paces(timelines=timelines, followed=followed))
    lost = [cut for cut in followed if followed[cut].track.is_lost]
    if lost:
        raise PlanError(f"The plan cannot be rendered yet, the subject was not found in {len(lost)} shots")

    print("The plan can be rendered, nothing is rendered yet")


def _render(
    *, timelines: list[Timeline], followed: dict[Cut, Followed], grader: Path, grade_strength: float, work_folder: Path,
    output_folder: Path,
) -> None:
    """
    The shots of all reels share one queue, so no core waits for the end of a reel
    """
    output_folder.mkdir(parents=True, exist_ok=True)
    for timeline in timelines:
        _empty_folder(folder=work_folder / timeline.reel.name)
    parts = dict(zip(followed, _collect(
        items=followed,
        action=lambda cut: make_shot(
            cut=cut, centers=followed[cut].track.centers, grader=grader, grade_strength=grade_strength,
            work_folder=work_folder / cut.reel.name,
        ),
        cost=_estimate_cost,
    ), strict=True))
    _collect(
        items=timelines,
        action=lambda timeline: join_reel(
            timeline=timeline, parts=[parts[cut] for cut in timeline.cuts],
            work_folder=work_folder / timeline.reel.name, output_file=output_folder / f"{timeline.reel.name}.mp4",
        ),
    )


if __name__ == "__main__":
    main()
