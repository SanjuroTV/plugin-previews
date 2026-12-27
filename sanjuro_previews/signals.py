"""What moves videos up the previews queue: the core's events, inside the write transaction of what happened (the
plugin host runs them only while the plugin is on). Reads are bounded: the videos concerned, their files and sheets
by primary key, and at most a few rows of `ix_videos_series`."""

from sqlalchemy import select

from sanjuro.plugin_api.models import Video
from . import queue

# Videos queued from one add to My List or a collection (an editor can add hundreds; the walk has the rest).
ADDED_MAX = 50
# A series added to My List: its first few episodes.
FIRST = 3


def on_new_videos(db, video_ids, data_dir=None):
    """Videos a scan created."""
    queue.enqueue(db, [(i, "new") for i in video_ids])


def on_picture_changed(db, video_ids):
    """How videos' pictures are shown changed (Touch-ups' Picture shape): their frames are made again."""
    queue.enqueue(db, [(i, "new") for i in video_ids])


def on_progress(db, video, *, first, completed=False):
    """Someone started a video: it goes first, unless it's finished."""
    if first and not completed:
        queue.enqueue(db, [(video.id, "watching")])


def on_my_list(db, video_id=None, series_id=None, video_ids=()):
    """Added to My List or a collection: the videos, or a series' first episodes."""
    ids = [video_id] if video_id else list(video_ids)[:ADDED_MAX]
    if series_id is not None:
        ids += list(
            db.scalars(
                select(Video.id)
                .where(Video.series_id == series_id, Video.visible.is_(True))
                .order_by(Video.season_no, Video.episode_no, Video.id)
                .limit(FIRST)
            )
        )
    queue.enqueue(db, [(i, "my_list") for i in ids if i])
