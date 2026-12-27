from typing import Final

# A frame may come this much before its slot. With it the frame times of 24 to 60 fps clips stay away from the borders
# of the slots at every speed in tenths, so jitter in the timestamps does not move a frame into the next slot
EARLY_SECONDS: Final[float] = 0.35 / 30


def pick_frames(*, rate: float) -> str:
    """
    Filter that keeps the first frame of every slot of 1/rate seconds, with its own time in the clip
    """
    return f"select='isnan(prev_t)+gt({_get_slot(time='t', rate=rate)},{_get_slot(time='prev_t', rate=rate)})'"


def space_evenly(*, rate: float, output_rate: float) -> str:
    """
    Filter that puts the picked frames onto an even grid, an empty slot repeats the frame before it
    """
    return f"setpts='{_get_slot(time='T', rate=rate)}/({output_rate}*TB)',fps={output_rate}"


def _get_slot(*, time: str, rate: float) -> str:
    return f"floor(({time}+{EARLY_SECONDS:.5f})*{rate})"
