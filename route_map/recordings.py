import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

from clips import Clip, probe_clip
from errors import ClipError

PIXEL_NAME: Final[re.Pattern[str]] = re.compile(r"PXL_(\d{8})_(\d{6})(\d{3})")


@dataclass(frozen=True)
class Recording:
    clip: Clip
    # Seconds since 1970, UTC
    start: float


def read_recording(*, path: Path, clock_shift_hours: float) -> Recording:
    start = _find_start(path=path) + clock_shift_hours * 60 * 60
    return Recording(clip=probe_clip(path=path), start=start)


def _find_start(*, path: Path) -> float:
    """
    When the camera began to record

    Pixel phones write the end of the recording into the file, and its start in UTC into the name. iPhones write the
    start, with the time zone. Other cameras write one time without a zone, UTC by the standard.
    """
    name = PIXEL_NAME.match(path.name)
    if name:
        date, time, milliseconds = name.groups()
        moment = datetime.strptime(date + time, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        return moment.timestamp() + int(milliseconds) / 1000

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if probe.returncode != 0:
        raise ClipError(f"{path}: {probe.stderr.strip()}")

    tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
    text = tags.get("com.apple.quicktime.creationdate", tags.get("creation_time"))
    if text is None:
        raise ClipError(
            f"{path}: no recording time in the file, so it has no place on the track. Leave it out with --skip"
        )

    moment = datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text.replace("Z", "+00:00")))
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
