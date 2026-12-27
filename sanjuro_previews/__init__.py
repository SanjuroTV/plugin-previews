"""Seek previews: small frames of every video, a frame every few seconds, kept as sheets so the player can show one
above the time when someone points at its bar or drags it. A plugin (Sanjuro’s docs/plans/2026-12-08-19-25-00-plugins.md);
the feature's own plan is Sanjuro’s docs/plans/2026-12-13-15-01-12-seek-previews.md.

- `config`: the width, the interval and the free-space floor; the running totals of space and length.
- `sheets`: making a video's sheets with ffmpeg, where they're kept, what the player is told.
- `queue`: its queue's reasons and which videos need sheets; the queue itself is the core's (`QUEUE`).
- `signals`: what moves a video up the queue, on the core's events.
- `walk`: the walk that queues every video once, and again when the settings change.
- `worker`: the queue's `process`, making one video's sheets.
- `web`, `backup`: its pages, the sheets' route and the watch page's part, its part of a backup.
"""

from sanjuro.plugin_api import BackupSection, Event, NavItem, Plugin, Queue, Read, Scan, Walk, Weight

from . import models  # noqa: F401  (its tables, for the metadata)

NAME = "previews"
# The release: `v` and this is its tag.
VERSION = "1.0.0"


def ctx():
    from sanjuro.plugin_api import context

    return context(NAME)


def _lazy(module, name):
    """One of its functions, imported when it's first called (the manifest loads with the server)."""

    def run(*args, **kwargs):
        import importlib

        return getattr(importlib.import_module(f"{__name__}.{module}"), name)(*args, **kwargs)

    return run


def _signal(name):
    def run(ctx, db, **data):
        from . import signals

        return getattr(signals, name)(db, **data)

    return run


def _blueprint():
    from .web import bp

    return bp


def _export(ctx, db, out):
    from . import backup

    return backup.export(db, out)


def _replace(ctx, db, section):
    from . import backup

    return backup.replace(db, section)


def _available():
    from .sheets import available

    return available()


def _reasons():
    from .queue import REASONS

    return REASONS


QUEUE = Queue(
    name="videos",
    label="Seek previews",
    verb="Making previews",
    description="Makes small frames of each video, so the player can show one above the time on its bar.",
    subjects=("video",),
    process=_lazy("worker", "process"),
    describe=_lazy("web", "describe"),
    outcome=_lazy("web", "outcome_text"),
    reasons=_reasons(),
    when="nightly",
    heavy=True,
    # Measured on the main server: about 25 seconds of video a second, over its mix of sizes.
    weight=Weight("seconds", "of video", per_s=25),
    noun=("video", "videos"),
    can_run=_available,
    unavailable="ffmpeg isn’t installed here",
    on=_lazy("worker", "on"),
    off_text="Waiting for space: the data folder has less free space than Settings keeps",
    walks=(Walk("library", "videos", "walk", _lazy("walk", "rows"), batch=500, per_turn=4, every="once",
                version=_lazy("walk", "version"), again=True),),  # fmt: skip
    who="scan",
    caught_up="Every video has its previews",
    next_hint="In the order they’ll run. What someone is watching goes first.",
)


PLUGIN = Plugin(
    name=NAME,
    label="Seek previews",
    version=VERSION,
    description="Shows a small frame above the time when someone points at the player's bar or drags it.",
    in_short={"files": "Takes the small frames from them.", "programs": "ffmpeg."},
    api="1.1",
    license="Apache-2.0",
    package=__name__,
    tables=("preview_sheets",),
    reads=(
        Read("videos", "each video's file, length and whether it's shown"),
        Read("media_files", "each video's file, its size in pixels and its fingerprint"),
        Read("series", "each episode's series, for the queue's page"),
    ),
    scans=(
        Scan(
            "walk", "videos",
            "turning it on, and changing the width or the interval, walks every video once, in keyset batches of 500, to queue them",
            "2026-12-13",
        ),
    ),  # fmt: skip
    events=(
        Event("videos.added", _signal("on_new_videos"), "a scan found new videos, to make theirs"),
        Event("progress.saved", _signal("on_progress"), "someone started a video, to make its frames first"),
        Event("my_list.added", _signal("on_my_list"), "a video or series was saved, to make its frames sooner"),
        Event("videos.picture_changed", _signal("on_picture_changed"), "a video's picture is shown at a new shape, to make its frames at it"),
    ),
    queues=(QUEUE,),
    programs=("ffmpeg",),
    media="it reads each video's pictures",
    nav=(NavItem("previews", "Seek previews", "previews.queue", "scan", ("previews.settings",)),),
    settings_page="previews.settings",
    status=_lazy("web", "status_line"),
    provides={"previews": _lazy("web", "previews")},
    backup=BackupSection(1, _export, _replace, "its settings (the frames are made again)", remade="seek previews"),
    blueprint=_blueprint,
)
