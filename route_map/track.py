import bisect
import itertools
import math
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

from errors import PlanError

EARTH_RADIUS_KILOMETERS: Final[float] = 6371.0


@dataclass(frozen=True)
class TrackPoint:
    # Seconds since 1970, UTC
    time: float
    latitude: float
    longitude: float


@dataclass(frozen=True)
class Track:
    points: tuple[TrackPoint, ...]

    @property
    def start(self) -> float:
        return self.points[0].time

    @property
    def end(self) -> float:
        return self.points[-1].time

    def find_position(self, *, time: float) -> float:
        """
        Place on the track at a moment, 2.5 is halfway between the third and the fourth point
        """
        if time <= self.start:
            return 0.0

        if time >= self.end:
            return float(len(self.points) - 1)

        after = bisect.bisect_right(self.points, time, key=lambda point: point.time)
        first, second = self.points[after - 1], self.points[after]
        return after - 1 + (time - first.time) / (second.time - first.time)

    def cut(self, *, start: float, end: float) -> "Track":
        """
        The part between two moments, at least two points
        """
        first = min(int(self.find_position(time=start)), len(self.points) - 2)
        last = max(math.ceil(self.find_position(time=end)), first + 1)
        return Track(points=self.points[first:last + 1])

    def measure_kilometers(self) -> list[float]:
        """
        Distance from the start to every point
        """
        distances = [0.0]
        for first, second in itertools.pairwise(self.points):
            distances.append(distances[-1] + _get_kilometers(first=first, second=second))
        return distances


def read_track(*, file: Path) -> Track:
    if not file.is_file():
        raise PlanError(f"No track at {file}")

    try:
        root = ElementTree.fromstring(_read_xml(file=file))
    except (ElementTree.ParseError, zipfile.BadZipFile, UnicodeDecodeError) as error:
        raise PlanError(f"{file.name}: not a GPX, KML or KMZ file, {error}") from None

    found = _read_gpx_points(root=root) or _read_kml_points(root=root)
    points: list[TrackPoint] = []
    for point in sorted(found, key=lambda point: point.time):
        if not points or point.time > points[-1].time:
            points.append(point)
    if len(points) < 2:
        raise PlanError(
            f"{file.name}: no points with a time in it. The clips are matched by time, so record the track with an app "
            "that saves it, and export the track itself, not a planned route"
        )

    return Track(points=tuple(points))


def _read_xml(*, file: Path) -> bytes:
    if file.suffix.lower() != ".kmz":
        return file.read_bytes()

    with zipfile.ZipFile(file) as archive:
        documents = [name for name in archive.namelist() if name.lower().endswith(".kml")]
        if not documents:
            raise PlanError(f"{file.name}: no KML inside")

        return archive.read(documents[0])


def _read_gpx_points(*, root: ElementTree.Element) -> list[TrackPoint]:
    points = []
    for element in root.iterfind(".//{*}trkpt"):
        time = element.findtext("{*}time")
        if time:
            points.append(TrackPoint(
                time=_parse_time(text=time), latitude=float(element.attrib["lat"]),
                longitude=float(element.attrib["lon"]),
            ))
    return points


def _read_kml_points(*, root: ElementTree.Element) -> list[TrackPoint]:
    """
    Points of Google's gx:Track, and of the lines that Organic Maps and Maps.me save with a list of times next to them
    """
    points = []
    for placemark in root.iterfind(".//{*}Placemark"):
        times = [element.text for element in placemark.iterfind(".//{*}timestamp")]
        places = [
            place.split(",") for line in placemark.iterfind(".//{*}LineString/{*}coordinates")
            for place in (line.text or "").split()
        ]
        if not times:
            continue

        if len(times) != len(places):
            raise PlanError(f"The track has {len(places)} points and {len(times)} times, they cannot be matched")

        points.extend(
            TrackPoint(time=_parse_time(text=time), latitude=float(place[1]), longitude=float(place[0]))
            for time, place in zip(times, places, strict=True) if time
        )
    for track in root.iterfind(".//{*}Track"):
        times = [element.text for element in track.iterfind("{*}when")]
        places = [element.text.split() for element in track.iterfind("{*}coord")]
        points.extend(
            TrackPoint(time=_parse_time(text=time), latitude=float(place[1]), longitude=float(place[0]))
            for time, place in zip(times, places, strict=True) if time and place
        )
    return points


def _get_kilometers(*, first: TrackPoint, second: TrackPoint) -> float:
    latitudes = math.radians(first.latitude), math.radians(second.latitude)
    north = latitudes[1] - latitudes[0]
    east = math.radians(second.longitude - first.longitude)
    chord = math.sin(north / 2) ** 2 + math.cos(latitudes[0]) * math.cos(latitudes[1]) * math.sin(east / 2) ** 2
    return 2 * EARTH_RADIUS_KILOMETERS * math.asin(math.sqrt(chord))


def _parse_time(*, text: str) -> float:
    moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
