---
name: reel-maker
description: Turn a folder of drone clips into social reels on a Mac - three vertical and three horizontal variants to choose from, then a final built from the user's feedback, cut to the beat of a track, with a crop that follows the car, mild color enhancement, everything from the command line. Set up for off-road footage of a red Toyota 4Runner, and easy to retune for another car, bike or boat in `settings.json`. Also puts a map next to any clips, with a dot that follows a GPS track. Use whenever the user wants a reel, clip, edit or montage made from drone or off-road footage, even if they only drop a folder and say «смонтируй ролик», «сделай рилс из этих клипов», «нарежь видос с поездки», "make a video from these", or has a GPX, KML or KMZ track to show with the clips («вставь карту в видео», «видео с картой»). macOS only.
---

# Reel maker

This file is about reels. For a video with a map and a GPS track read [route_map/ROUTE_MAP.md](route_map/ROUTE_MAP.md) instead: it is a separate section, and of this file it needs only "Setup" and, for a track of music, "Choose the music".

From a folder of clips to several variants of a vertical and a horizontal reel, and from the user's reaction to them to one final of each.

The user does not want to watch the footage or choose moments. You look at contact sheets, pick the shots, render and check your own result. The user watches only finished reels and says what they like and what they don't: people find it much easier to choose between real videos than to describe the ideal one in advance.

Paths below: `SKILL` is this skill's folder, `WORK` is a scratch folder, `PYTHON` is the Python from "Setup". Quote every path that has spaces.

## Settings

`SKILL/settings.json` holds the defaults: what to follow and its color, the number of variants, color strength, reel length, speeds, output folder. `SKILL/settings.local.json`, when it exists, overrides single values of it and stays out of git, so an update of the skill never touches it. Read both first; "settings" below means the two together.

When the footage shows another subject than `subject`, or the user asks for another pace, put the difference into this reel's plan and offer to save it in `settings.local.json`. The scripts need no edits. When the footage shows something else than the user described, such as a car of another color, say so and ask whether it is the right folder.

## Setup

The scripts need macOS, Python 3.10 or newer with Pillow 10.1 or newer, `ffmpeg` and Apple's Swift compiler. They check this at the start and list what is missing with the command to get it. Ask the user before installing anything.

Pillow goes into a virtual environment when no Python on the Mac has it, and `PYTHON` is then `WORK/venv/bin/python`:

```bash
python3 -m venv WORK/venv && WORK/venv/bin/pip install "Pillow>=10.1"
```

## 1. Look at the footage

```bash
PYTHON -B SKILL/scripts/survey.py WORK/survey "<footage folder>"
```

It takes the videos of the folder and its subfolders, prints the name to use in the plan, orientation and duration of each, and writes sheets with one frame a second, each labelled with its second in the clip. A file that cannot be read is listed at the end. Read every sheet. Note for each clip:

- when the subject is close, and when it actually drives;
- drone moves worth showing (fly-around, pass behind a tree or bush, reveal), with the second they start and end;
- when people walk or run, as opposed to standing or riding on the side steps.

One frame a second is too coarse for the edges of a move. Look closer before fixing the shot; the labels still show seconds of the clip:

```bash
PYTHON -B SKILL/scripts/survey.py WORK/survey "<clip>" --start 12 --end 18 --fps 4
```

Small details need large frames. `--grid` gives them, with a grid in shares of the frame for reading off the box of a subject:

```bash
PYTHON -B SKILL/scripts/survey.py WORK/survey "<clip>" --start 12 --end 14 --fps 3 --grid
```

Somebody strolling next to the car looks like standing in a coarse sheet. Before a shot with a person outside the car goes faster than people may, look at it this way.

## 2. Choose the music

Music belongs to a reel, not to the skill: choose it anew for this footage and this user, and keep it out of `settings.json`.

1. A track the user gave or named comes first. In a folder of tracks go by the names, the tags and the tempo printed below.
2. Otherwise look for tracks that fit what the sheets show. Mixkit (https://mixkit.co/free-stock-music/) sorts by mood and genre and needs no account. The starting mood is under "The style".
3. You cannot hear, so go by the genre, the mood tags, the tempo and the length on the page. Take up to three clearly different tracks, one per variant number: `vertical-1` and `horizontal-1` share the first, and so on. With fewer tracks than variants, repeat one. The user then judges the music where it matters, under the picture.
4. Show the user the names with links and sizes in one message, and download them into `WORK/music/` after a yes.

The shots are measured in beats, so learn the length of a beat before planning them:

```bash
PYTHON -B SKILL/scripts/music.py WORK/music/* --seconds 30
```

It prints the tempo, the seconds per beat, how many beats fill the reel, and where the loudest stretch begins. When the tempo differs from the one the page of the track gives, repeat with `--tempo` and put the same number into `music_tempo`.

## 3. Write the plan

Make `variants_per_format` vertical and as many horizontal reels, named `vertical-1`, `vertical-2`, `horizontal-1` and so on. A number in the user's request wins.

Decide the idea of each variant before choosing its shots. The variants exist to learn the user's taste, so they must differ in ways a viewer notices at once:

- **the opening**: another strong move first in each;
- **the rhythm**: few long shots, an even mix, or many short ones;
- **the emphasis**: the car close up, the landscape, or the people and the tricks.

Every variant is a complete reel that follows "The style", not a rough draft. Variants may share the best moments, inside one variant a moment appears once. A 30 second reel eats about 90 seconds of clips, so with less than that per variant they start to share most moments. Give each at least a third of shots of its own; where that fails, make fewer reels and tell the user.

Write `WORK/plan.json`:

```json
{
  "reels": {
    "vertical-1": {"width": 1080, "height": 1920, "music": "music/<track>.mp3", "shots": [
      {"clip": "<file>", "start": 12.0, "beats": 8},
      {"clip": "<file>", "start": 3.5, "beats": 4, "speed": 2.5, "zoom": 1.4}
    ]},
    "horizontal-1": {"width": 1920, "height": 1080, "music": "music/<track>.mp3", "shots": [
      {"clip": "<file>", "start": 40.0, "beats": 6, "speed": 3.0, "zoom": 1.6}
    ]}
  }
}
```

| shot field | meaning |
|---|---|
| `clip` | the name printed by `survey.py`, from the footage folder, or a full path |
| `start` | second in the clip |
| `beats` | length of the shot in the reel, a whole number. The shot takes beats × seconds per beat × `speed` of the clip |
| `speed` | clip seconds per reel second, default 1 |
| `zoom` | crop tighter than the widest possible crop, default 1.0, the widest. A 4K clip stays sharp up to about 2 in a horizontal reel, and a horizontal one up to about 1.6 in a vertical reel; `--check` says when a shot gets soft |
| `subject_height` | where the subject sits in the crop, 0 top to 1 bottom, default 0.55 |
| `subject_box` | `[left, top, width, height]` of the subject in the first frame of the shot, in shares of the frame |
| `manual_centers` | `[[seconds, horizontal share of frame], ...]`; one point keeps the crop still |

| reel field | meaning |
|---|---|
| `music` | the track, a full path or a path from the folder of the plan |
| `music_start` | second of the track, default is where its loudest stretch begins |
| `music_tempo` | beats per minute, when the detected tempo is wrong |
| `is_cut_to_music` | `false` gives a fixed beat of 0.5 s instead of the beat of the track |

Next to `reels` the plan may hold `subject_color` and `grade_strength` (0 to 1) in place of the values from the settings.

### How the crop finds the subject

1. **By color**, the default. Works for a colorful subject that is the only large thing of its color. It cannot follow white, black, grey, silver or any dull color, such as a dusty maroon.
2. **By box**, with `subject_box`. Apple's object tracker follows whatever is in the box, any color. Use it for a white or black car, or when a roof, sign or jacket has the subject's color. The subject must be visible in the first frame of the shot. Read the numbers off a `--grid` sheet that begins at the `start` of the shot.
3. **By hand**, with `manual_centers`. For landscapes, for two subjects that must share the frame, such as a runner and the car, and for shots where both ways above fail. Seconds are clip seconds from the start of the shot, so at `speed` 3 a pan over 2 reel seconds takes 6. The crop then stays at mid-height of the frame, and `subject_height` moves it up or down.

## The style

Each rule here comes from a reel that had to be redone, so apply them from the first render. A user with other wishes wins.

- **Action.** Short shots, a new angle at every cut, orbits, close passes. Open with the best move. No safety-first selection or caveats.
- **Length** `reel_seconds`, with `shots_per_reel` shots. `--check` in step 4 prints the length and the beat.
- **No borders.** Always crop, never pad.
- **Horizontal reels use horizontal clips only.** A 16:9 crop of a vertical clip frames the car far too tight. Vertical reels may mix both. The script refuses the wrong mix.
- **A striking drone move is shown whole.** Lengthen the shot rather than cut into the move. The one exception is a vertical reel where the subject comes so close that it outgrows the crop: end the shot there, and show the whole move in a horizontal reel.
- **People on foot** go at `speed.people_on_foot_at_most`. A faster gait looks fake at once. Speed up the part where they stand, ride or are hidden.
- **Driving shots are fast, judged by how they read on screen.** A small far car barely crosses the frame, so wide shots need `speed.wide_driving`. A close car takes `speed.close_driving`, orbits with nobody walking take `speed.orbit`. Never slow a wide shot down; slow motion (`speed.fast_close_pass`) suits only a very fast close pass.
- **Equal pace in both formats.** The horizontal reels tend to come out slower.
- **Mild color.** `grade_strength` 0.5 looks natural, 0.75 already hurts the eyes.
- **Music** is driving and uplifting, a sunset drive with a beat. Chill tracks kill the action, orchestral ones make a film trailer of it.

## 4. Check and render

```bash
PYTHON -B SKILL/scripts/make_reel.py "<footage folder>" WORK/plan.json WORK/render "<output folder>" --check
```

`--check` takes about 10 seconds for two reels and 30 for six and renders nothing. It lists every problem of the plan at once. When there is none, it prints each reel with one line per shot, and each line is there to be acted on:

- **followed in N of M frames**: a low count means the shot needs `subject_box` or `manual_centers`, `SUBJECT NOT FOUND` needs it for sure. A full count only means that something was followed, so look at the framing sheet too.
- **framing**: the path of a picture with four moments of every shot as the crop will show them. Read it for every reel. It shows a tracker that drifted off, a subject cut by the edge and a moment used twice, before any time goes into rendering.
- **speed**: how fast the subject goes over the ground as the viewer sees it, in frame sizes per second. The movement of the drone is taken out, so shots and reels can be compared. `MUCH SLOWER` or `MUCH FASTER` marks a shot that stands out more than 3.5 times from its reel. Change its `speed` or `zoom` as long as the ranges of the settings allow it, else leave it. Only movement across the frame counts: `hardly moves across the frame` is a parked car, or one that drives straight away from the camera or towards it, and there your eyes decide.
- **Speed of the reels**, the last line, compares the typical speeds. Even them out until no reel is marked `SLOWER` or `FASTER`, that is what makes them feel equally fast. 0.2 is lively, 0.1 already looks slow. Raise a slow reel with a higher `speed` or a tighter `zoom` on its wide shots.

The same command without `--check` renders. All shots of all reels run in parallel, as many at once as the Mac has power for, so render every reel in one command and never one after another. Two reels take about 40 seconds on an M4 Max and six under two minutes; older Macs need longer. Run it in the background. `--reel horizontal-1` handles one reel and can be repeated.

The output folder is what the user named, else `output_folder` of the settings inside the current project. When it already exists from another shoot, take a new name: files with the same reel name are overwritten.

## 5. Check your own result

The user's attention goes to taste, so catch the faults yourself.

```bash
PYTHON -B SKILL/scripts/survey.py WORK/check "<output folder>" --fps 2
```

Read the sheets and fix what fails, then render that reel again:

- the subject stays in frame in every shot;
- each drone move starts and ends inside its shot;
- nobody hurries on foot;
- wide shots do not crawl;
- the same moment does not appear twice in one reel;
- the variants of one format look different from each other.

`WORK/render/<reel>/comparison.jpg` shows frames before and after grading.

## 6. Hand over for review

Give the user all variants. Copy `plan.json` and the `music` folder into the output folder as they are, so that the paths in the plan still work: the feedback may come in another session, after `WORK` is gone.

Describe each variant in one line: its length, the number of shots, its track, and its idea in plain words, such as "opens with the pass behind the tree, few long shots". Say which one you would pick in each format and why. Name what you could not judge: the sound and the smoothness of motion, which frames cannot show.

Then ask one open question: what they like and what they don't. Tell them that a time is enough to point at a place, "vertical-2, the 12th second".

## 7. Turn the feedback into the final

- **Find the shot.** The list from `--check` translates a time in a reel into its shot.
- **Sort each remark.** One about a single shot changes that shot. One about taste, such as "people run too fast" or "too contrasty", applies to every reel from now on, in both formats.
- **Build on what they liked.** Take the favorite variant as the base and move the liked shots of the others into it, or put the liked track under it. The cuts move to the beat of the new track by themselves, only the length changes. Leave everything they did not mention as it was: an unasked change costs a round.
- **Render under a new name**, `vertical-1b`, then `vertical-1c`, so that the user can compare it with the previous one. Render only what changed, with `--reel`.
- **When a whole format misses**, make a new set of variants in the direction of the feedback instead of repairing one.

Repeat until the user accepts one reel per format. Call these `vertical-final` and `horizontal-final`, then ask before moving the other variants, the plan and the tracks to the Trash.

Offer to keep the lessons that hold for future reels: put them into `settings.local.json`, numbers under their own names and rules as sentences in a list `style`. The rules of that list win over "The style" above.

Posting anywhere needs the user's explicit approval.
