"""Film strip files: the small camera frames of one bag, for scrolling through it.

One file per bag: a line of JSON ({"duration_ns", "times", "sizes"}), then the JPEGs back to back.
Times are nanoseconds from the start of the bag. No Qt or ROS here; extract.py makes the frames.
"""
import json
import os
from bisect import bisect_right
from dataclasses import dataclass

from .files import atomic_write


@dataclass
class Strip:
    duration_ns: int
    times: list  # of each frame, in ascending order
    images: list  # JPEG bytes

    def frame_at(self, fraction):
        """Index of the frame showing at this fraction (0..1) of the bag."""
        return max(0, bisect_right(self.times, fraction * self.duration_ns) - 1)


def estimated_size(duration_ns, width, fps):
    """Roughly how many bytes the strips of this much recording take: measured 24 kB per frame at 480 px
    and growing with the area. Very wide ones turn out somewhat smaller than this."""
    return duration_ns / 1e9 * fps * 24_300 * (width / 480) ** 2


def sample_times(start_ns, end_ns, period_ns, read_at):
    """Yield read_at(t) at every `period_ns` from start to end. read_at returns (time, data) of the first
    message at or after t, or None when there are no more; periods without messages are skipped."""
    t = start_ns
    while t <= end_ns:
        found = read_at(t)
        if found is None:
            return
        yield found
        t = start_ns + ((max(found[0], t) - start_ns) // period_ns + 1) * period_ns


def write_strip(path, strip):
    head = {"duration_ns": strip.duration_ns, "times": strip.times, "sizes": [len(i) for i in strip.images]}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write(path, json.dumps(head).encode() + b"\n" + b"".join(strip.images))


def read_strip(path):
    """The Strip in a file, or None if it is missing or unreadable."""
    try:
        with open(path, "rb") as fh:
            head = json.loads(fh.readline())
            images = [fh.read(n) for n in head["sizes"]]
        if not images or len(head["times"]) != len(images) or [len(i) for i in images] != head["sizes"]:
            return None
        return Strip(max(1, head["duration_ns"]), head["times"], images)
    except (OSError, ValueError, KeyError, TypeError):
        return None
