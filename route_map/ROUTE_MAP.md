# Route map

Puts a map next to footage: the clips, sped up, on one side and the map on the other. A dot moves along the GPS track and is always where the clip was filmed. Works for phone, dashboard and drone clips.

`SKILL`, `WORK` and `PYTHON` mean the same as in `SKILL.md`. The Mac must be online, because the map comes from Apple Maps.

## 1. Get the track

A GPX, KML or KMZ file with a time at every point. The clips are matched by time, so a planned route without times does not work. Organic Maps, Maps.me and Google's `gx:Track` are read directly, nothing needs converting. When the user has only a link or a screenshot of the route, ask for an export of the recorded track.

## 2. Match the clips

```bash
PYTHON -B SKILL/route_map/make_route_video.py "<footage folder>" "<track>" WORK/route "<output.mp4>" --check
```

It takes seconds, prints every clip with its time in UTC and its kilometer on the track, and draws `WORK/route/overview.png`, the map with a number where each clip begins. Look at the map and at the list:

- **LEFT OUT, recorded outside the time of the track**: another day, or a camera with a wrong clock. When no clip matches, the script says which shift of the clock would help. When only the clips of one camera are off, compare with what they show, and run that camera's clips as a folder of their own with `--clock-shift`: the shift applies to all clips of a run.
- **A clip in an impossible place**, such as a river crossing far from any river: the clock of that camera is wrong too.
- **A short squiggle in a corner of a large map**: the track holds the drive from home as well. `--filmed-part` shows it from the first clip to the last one. It also keeps the user's home off the map, so offer it whenever the track begins in a town.

The start of a clip comes from the name for Pixel phones (their files store the end of the recording), and from the file for iPhones and other cameras. Clips that went through an editor or a messenger often lose the time, and then only the originals help.

## 3. Render

The same command without `--check`. A video of 40 seconds takes about as long to render on an M4 Max. Run it in the background.

| option | meaning |
|---|---|
| `--speed` | clip seconds per second of video, default 5. 10 was too fast to see anything from inside a car |
| `--size` | default `2160x1920`, two vertical halves side by side, right for vertical phone clips. `1080x1920` puts the clip above the map for a story or a reel, right for horizontal clips |
| `--map` | `satellite` (default) for mountains and dirt roads, `standard` when the names of roads and villages matter |
| `--filmed-part` | the track from the first clip to the last one |
| `--clock-shift` | hours to add to the clock of the camera |
| `--skip` | name of a clip to leave out, can be repeated |
| `--music`, `--music-start` | a track and the second it begins at. Without it the video is silent, the sound of the clips is always dropped |

Clips go in the order they were recorded, each at full length. The dot slides quickly over the road between two clips. HDR clips are converted to normal colors by Apple's own converter.

## 4. Check and hand over

```bash
PYTHON -B SKILL/scripts/survey.py WORK/route_check "<output.mp4>"
```

Read the sheets: the dot moves on, the clip fills its half, and nothing important is cropped away. Long boring clips are the usual complaint, so name the longest ones to the user and offer to skip them or to raise the speed.
