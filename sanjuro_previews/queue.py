"""The previews queue: the core's (`ctx.queue("videos")`, `plugin_api.queue`), declared in the manifest. What's here
is the plugin's own: its reasons, and which videos need sheets. A video's weight is its length, so the page shows
the hours waiting. Reads are bounded: videos and files by primary key `IN (...)`, their sheets by fingerprint
`IN (...)` (the primary key).
"""

from sqlalchemy import select

from sanjuro.plugin_api import Reason, library
from sanjuro.plugin_api.models import MediaFile, Video
from sanjuro.plugin_api.queue import Item
from . import config as previews_config, ctx, sheets
from .models import PreviewSheet

NAME = "videos"
# Why a video is where it is, best first. Signals fade to "Library" after 30 days in the queue.
REASONS = (
    Reason("watching", "Someone’s watching", "watching", fades_to="library", after_days=30),
    Reason("my_list", "On My List", "saved", fades_to="library", after_days=30),
    Reason("new", "New", "new"),
    Reason("library", "Library"),
)
CHUNK = 500


def handle():
    return ctx().queue(NAME)


def needing(db, videos, config=None):
    """Which of these videos have no sheets at the current settings: `{video_id}`. Reads their files and sheets by
    primary key `IN (...)`, a chunk at a time."""
    config = config or previews_config.load(db)
    shown = [v for v in videos if v.visible and v.file_id is not None]
    prints = {}
    for start in range(0, len(shown), CHUNK):
        file_ids = [v.file_id for v in shown[start : start + CHUNK]]
        prints.update(db.execute(select(MediaFile.id, MediaFile.fingerprint).where(MediaFile.id.in_(file_ids))).all())
    records = {}
    values = list(set(prints.values()))
    for start in range(0, len(values), CHUNK):
        chunk = values[start : start + CHUNK]
        records.update({r.fingerprint: r for r in db.scalars(select(PreviewSheet).where(PreviewSheet.fingerprint.in_(chunk)))})
    # The shape each is drawn at where a plugin corrects it (Touch-ups): its sheets are made again when it changes.
    shapes = library.display_shapes(db, shown) if shown else {}
    wanted = set()
    for video in shown:
        record = records.get(prints.get(video.file_id))
        expected = sheets.tag(config.width, config.every, sheets.dar(shapes.get(video.id)))
        if not (record is not None and record.tag == expected and sheets.present(record)):
            wanted.add(video.id)
    return wanted


def items(videos, reason, wanted):
    return [Item(v.id, reason, weight=v.duration_s or 0.0) for v in videos if v.id in wanted]


def enqueue(db, entries):
    """Queue videos, or move them up: `entries` is `[(video_id, reason)]`. Hidden videos, and those whose sheets
    are made, aren't queued; a finished one whose sheets are for other settings is queued again. Reads: the videos
    by primary key `IN (...)`. Returns how many were queued or moved."""
    if not entries:
        return 0
    ids = list(dict.fromkeys(video_id for video_id, _reason in entries))
    videos = {v.id: v for v in db.scalars(select(Video).where(Video.id.in_(ids)))}
    wanted = needing(db, list(videos.values()))
    found = [Item(i, reason, weight=videos[i].duration_s or 0.0) for i, reason in entries if i in wanted]
    return handle().enqueue(db, found, again=True)
