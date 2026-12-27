# reel-maker

A Claude Code skill that turns a folder of drone clips into short social reels on a Mac.

You give Claude the folder. It looks through the footage, picks the shots, and renders three vertical and three horizontal reels, cut to the beat of a track. You say what you like in them and what you don't, and Claude builds one final reel per format from your answer.

The scripts keep the car in frame with a moving crop, so there are no black borders. They also measure how fast the car goes over the ground on screen, which lets Claude even out shots that crawl or race next to the others. Colors go through the automatic adjustments of Apple's Core Image at half strength.

Tracking, color and rendering run on your Mac. Claude chooses shots by looking at small preview frames, so those frames do go to Claude.

## Route map

A separate section of the skill puts a map next to any footage: the clips, sped up, on one side and a dot that follows your GPS track on the other. Give Claude the clips and the track (GPX, KML or KMZ, with times in it). Every clip finds its place on the track by the time it was recorded. The map comes from Apple Maps, so this part needs the internet, and Apple learns which area you asked for.

## Requirements

- macOS with the Xcode Command Line Tools (`xcode-select --install`)
- `ffmpeg` (`brew install ffmpeg`)
- Python 3.10 or newer with Pillow 10.1 or newer
- Claude Code

The scripts check this when they start and tell you what is missing.

## Install

```bash
git clone https://github.com/agrml/reel-maker-skill ~/.claude/skills/reel-maker
```

To update, run `git pull` in that folder.

## Use

Tell Claude something like "make reels from the clips in ~/Movies/weekend". You can name a track or let Claude suggest a few. No music comes with the skill.

For a map: "put a map with track.gpx next to the clips in ~/Movies/weekend".

## Settings

The defaults are for off-road footage of a red Toyota 4Runner. `settings.json` holds the subject and its color, the number of variants, the reel length, the speeds and the color strength. Put the values you want to change into `settings.local.json` next to it:

```json
{
  "subject": {"name": "orange Jeep Wrangler", "color": "#e85a1a"},
  "variants_per_format": 2
}
```

Git ignores that file, so updates leave it alone.

The subject is followed by its color. That fails for a car that is white, black, grey or the color of the sky, so Claude marks such a car with a box and Apple's object tracker follows it.

## License

MIT, see [LICENSE](LICENSE).
