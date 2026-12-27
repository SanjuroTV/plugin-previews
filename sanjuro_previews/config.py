"""Seek previews' settings, the plugin's own (`ctx.settings`, read in one statement): how wide frames are, how far
apart, and how much free space the data folder keeps before the queue waits. On or off is the plugin's state
(Plugins › Manage); when it runs and its pause are the core's, for its queue. The space used so far is a running
total kept here too (`USED`, and the length of video they cover, `MADE_S`), changed as sheets are added and
removed: never a sum over the table. A second pair (`NOW_USED`, `NOW_MADE_S`) counts only the sheets made at the
current width and interval, starting from nothing when they change: the space estimates go by it, so frames made
at other settings don't price the new ones, and a video waiting to be made again isn't counted twice. (Going back to
settings used before counts the sheets still kept at them only as they're made again.)"""

from dataclasses import dataclass

from sanjuro.plugin_api import schedule
from . import ctx

WIDTH = "width"
EVERY = "every"
FLOOR = "floor_gb"
USED = "used_bytes"
MADE_S = "made_seconds"
# The same, for the sheets made at the current width and interval only: what the estimates go by.
NOW_USED = "now_used_bytes"
NOW_MADE_S = "now_made_seconds"

# The choices: frame widths in px and the seconds between frames. Choices, not free fields (maintainer, 2026-12-13).
WIDTHS = (160, 240, 320, 480)
EVERIES = (5, 10, 20, 30)
FLOORS = (5, 10, 20, 50)
DEFAULT_WIDTH = 240
DEFAULT_EVERY = 10
DEFAULT_FLOOR = 10
# Measured on the main server (Sanjuro’s docs/plans/2026-12-13-15-01-12-seek-previews.md, "Measurements"): about 1 MB for an
# hour of video at 240 px, one every 10 seconds. Space grows with the frame's area, and with how many there are.
BYTES_PER_HOUR = 1_000_000


@dataclass
class Config:
    width: int = DEFAULT_WIDTH
    every: int = DEFAULT_EVERY
    floor_gb: int = DEFAULT_FLOOR
    used: int = 0
    made_s: float = 0.0
    now_used: int = 0
    now_made_s: float = 0.0
    window: tuple = None
    idle: bool = False

    @property
    def floor_bytes(self):
        return self.floor_gb * 1_000_000_000


def choice(value, choices, default):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number in choices else default


def load(db):
    found = ctx().settings.many(db, [WIDTH, EVERY, FLOOR, USED, MADE_S, NOW_USED, NOW_MADE_S])
    server = schedule.load(db)
    return Config(
        width=choice(found.get(WIDTH), WIDTHS, DEFAULT_WIDTH),
        every=choice(found.get(EVERY), EVERIES, DEFAULT_EVERY),
        floor_gb=choice(found.get(FLOOR), FLOORS, DEFAULT_FLOOR),
        used=max(0, int(found.get(USED) or 0)),
        made_s=max(0.0, float(found.get(MADE_S) or 0)),
        now_used=max(0, int(found.get(NOW_USED) or 0)),
        now_made_s=max(0.0, float(found.get(NOW_MADE_S) or 0)),
        window=server.window,
        idle=server.idle,
    )


def save(db, width, every, floor_gb):
    ctx().settings.set(db, WIDTH, str(width))
    ctx().settings.set(db, EVERY, str(every))
    ctx().settings.set(db, FLOOR, str(floor_gb))


def add_used(db, change, seconds, now_change, now_seconds):
    """Change the running totals in the caller's write: the space all the sheets take and the length of video they
    cover, and the same for the sheets at the current settings."""
    found = ctx().settings.many(db, [USED, MADE_S, NOW_USED, NOW_MADE_S])
    for key, delta in ((USED, change), (NOW_USED, now_change)):
        ctx().settings.set(db, key, str(max(0, int(found.get(key) or 0) + int(delta))))
    for key, delta in ((MADE_S, seconds), (NOW_MADE_S, now_seconds)):
        ctx().settings.set(db, key, f"{max(0.0, float(found.get(key) or 0) + float(delta)):.1f}")


def reset_now(db):
    """The width or the interval changed: nothing is made at the new ones yet."""
    ctx().settings.set(db, NOW_USED, "0")
    ctx().settings.set(db, NOW_MADE_S, "0")


def per_hour(config):
    """Bytes for an hour of video at the current settings: what's been made at them so far, or the measured rate."""
    if config.now_made_s >= 3600 and config.now_used:
        return config.now_used / (config.now_made_s / 3600)
    return BYTES_PER_HOUR * (config.width / DEFAULT_WIDTH) ** 2 * (DEFAULT_EVERY / config.every)


def estimate(config, hours, width=None, every=None):
    """Bytes for `hours` of video at a width and an interval (the current ones by default), scaled from the
    current rate by the frames' area and how many there are."""
    width, every = width or config.width, every or config.every
    return int(hours * per_hour(config) * (width / config.width) ** 2 * (config.every / every))

