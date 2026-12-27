"""
What a track offers to a reel: its tempo, the length of a beat and the place where its loudest stretch begins

Usage: python3 -B music.py <track>... [--seconds 30] [--tempo BPM]
"""

from __future__ import annotations

import argparse
import array
import dataclasses
import itertools
import json
import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from environment import check_environment
from errors import PlanError

# One octave, so every tempo has exactly one beat length in it
SHORTEST_BEAT_SECONDS: Final[float] = 0.325
LONGEST_BEAT_SECONDS: Final[float] = 0.65
BEAT_SEARCH_SECONDS: Final[float] = 20
# Noise scores about 2, music with a beat 3 to 10
MINIMUM_BEAT_CLARITY: Final[float] = 2.5
SAMPLE_RATE: Final[int] = 4000
HOP_SECONDS: Final[float] = 0.01


@dataclass(frozen=True)
class BeatGrid:
    period: float
    first_beat: float


def main() -> None:
    check_environment()
    parser = argparse.ArgumentParser()
    parser.add_argument("tracks", type=Path, nargs="+")
    parser.add_argument("--seconds", type=float, default=30, help="length of the reel")
    parser.add_argument("--tempo", type=float, help="beats per minute, when the detected tempo is wrong")
    arguments = parser.parse_args()
    for track in arguments.tracks:
        try:
            start = find_loudest_start(music=track, seconds=arguments.seconds)
            grid = find_beats(music=track, start=start, duration=arguments.seconds, tempo=arguments.tempo)
        except PlanError as error:
            sys.exit(str(error))

        print(
            f"{track.name}: {get_audio_duration(source=track):.0f} s, {60 / grid.period:.1f} bpm, "
            f"a beat is {grid.period:.3f} s, {arguments.seconds:g} s are {arguments.seconds / grid.period:.0f} beats, "
            f"the loudest stretch begins at {start:.0f} s"
        )


def find_loudest_start(*, music: Path, seconds: float) -> float:
    """
    Second at which the loudest stretch of the track begins
    """
    duration = get_audio_duration(source=music)
    samples = _decode_audio(music=music, filters="anull", trim=["-t", str(duration)])
    loudness = [
        math.sqrt(sum(value * value for value in samples[offset:offset + SAMPLE_RATE:8]))
        for offset in range(0, len(samples) - SAMPLE_RATE + 1, SAMPLE_RATE)
    ]
    window = math.ceil(seconds)
    if window >= len(loudness):
        return 0.0

    return float(max(range(len(loudness) - window), key=lambda start: sum(loudness[start:start + window])))


def find_beats(*, music: Path, start: float, duration: float, tempo: float | None) -> BeatGrid:
    """
    Fit an evenly spaced grid to the rises of the bass energy
    """
    length = max(duration, BEAT_SEARCH_SECONDS)
    samples = _decode_audio(music=music, filters="lowpass=f=150", trim=["-ss", str(start), "-t", str(length)])
    hop = round(SAMPLE_RATE * HOP_SECONDS)
    energy = [
        math.log1p(sum(value * value for value in samples[offset:offset + hop]) / hop)
        for offset in range(0, len(samples) - hop + 1, hop)
    ]
    onsets = [0.0] + [max(current - previous, 0.0) for previous, current in itertools.pairwise(energy)]

    def score(grid: BeatGrid) -> float:
        values = []
        position = grid.first_beat / HOP_SECONDS
        while position < len(onsets) - 1:
            share = position % 1
            values.append(onsets[int(position)] * (1 - share) + onsets[int(position) + 1] * share)
            position += grid.period / HOP_SECONDS
        return sum(values) / len(values)

    def find_best(*, shortest: float, longest: float, step: float) -> BeatGrid:
        periods = [shortest + step * number for number in range(round((longest - shortest) / step) + 1)]
        return max(
            (BeatGrid(period=period, first_beat=number * HOP_SECONDS) for period in periods
             for number in range(math.ceil(period / HOP_SECONDS))),
            key=score,
        )

    if tempo is None:
        period = find_best(shortest=SHORTEST_BEAT_SECONDS, longest=LONGEST_BEAT_SECONDS, step=0.001).period
    else:
        period = _fold_into_octave(period=60 / tempo)
    best = find_best(shortest=period - 0.001, longest=period + 0.001, step=0.0001)
    clarity = score(best) / max(sum(onsets) / len(onsets), 1e-9)
    if clarity < MINIMUM_BEAT_CLARITY:
        raise PlanError(
            f"No clear beat in {music.name} from {start:g} s (clarity {clarity:.1f}). "
            "Take another music_start or set is_cut_to_music to false"
        )

    return dataclasses.replace(best, first_beat=start + best.first_beat)


def get_audio_duration(*, source: Path) -> float:
    if not source.is_file():
        raise PlanError(f"No music at {source}")

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=duration:format=duration", "-of", "json", str(source)],
        stdout=subprocess.PIPE, text=True,
    )
    data = json.loads(probe.stdout) if probe.returncode == 0 else {}
    if not data.get("streams"):
        raise PlanError(f"{source}: no sound in this file")

    # Some containers give the duration of the whole file only
    return float(data["streams"][0].get("duration", data["format"]["duration"]))


def _fold_into_octave(*, period: float) -> float:
    while period > LONGEST_BEAT_SECONDS:
        period /= 2
    while period < SHORTEST_BEAT_SECONDS:
        period *= 2
    return period


def _decode_audio(*, music: Path, filters: str, trim: list[str]) -> array.array:
    decoded = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *trim, "-i", str(music), "-map", "0:a:0", "-ac", "1", "-af", filters,
         "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"],
        check=True, stdout=subprocess.PIPE,
    ).stdout
    return array.array("h", decoded)


if __name__ == "__main__":
    main()
