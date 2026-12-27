"""The walk that queues every video once: when the plugin is first turned on, and again when the width or the
interval change (the settings page restarts it). Approved by the maintainer on 2026-12-13
(Sanjuro’s docs/plans/2026-12-13-15-01-12-seek-previews.md, "Table scans and approvals"): the core walks `videos` by primary
key in batches of `BATCH`, a few batches per turn of the queue, off the request path (`plugin_api.queue.Walk`, its
cursor the core's). Each batch reads its videos by primary key `IN (...)`, and their files and sheets the same way
(`queue.needing`). After that, new videos and what people watch keep the queue up to date.
"""

from sqlalchemy import select

from sanjuro.plugin_api.models import Video
from . import queue

BATCH = 500
TURN = 4


def version():
    return "1"


def rows(ctx, read, ids):
    """What one batch of video ids needs queued: those without sheets at the current settings, in id order."""
    videos = list(read.scalars(select(Video).where(Video.id.in_(ids)).order_by(Video.id)))
    return queue.items(videos, "library", queue.needing(read, videos))
