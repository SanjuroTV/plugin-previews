"""Making one video's previews: the queue's `process` (the core runs the queue: `plugin_api.queue`). It runs ffmpeg
at low priority; when the queue has to stop partway (someone presses play during the day, the window ends, someone
pauses), ffmpeg is stopped and the video goes back to its place, to start again next time (a video takes minutes,
so there's nothing worth keeping of a partial run).

`flask plugins run previews` takes one turn of the queue, as the server would.
"""

import shutil
from datetime import timedelta

from sanjuro.plugin_api import library
from sanjuro.plugin_api.models import Video, utcnow
from sanjuro.plugin_api.queue import Done, Failed, Gone, Later, Stopped
from . import config as previews_config, ctx, sheets
from .models import PreviewSheet

# How long the queue waits for free space before it looks again.
SPACE_WAIT = timedelta(hours=1)


def current(record, config, shape=None):
    """Whether a file's sheets are those the settings (and the picture's shape) want, and still there."""
    return record is not None and record.tag == sheets.tag(config.width, config.every, shape) and sheets.present(record)


def free_bytes():
    return shutil.disk_usage(ctx().files).free


def space_ok(config):
    """Whether the data folder has more free space than the floor the settings keep."""
    try:
        return free_bytes() >= config.floor_bytes
    except OSError:
        return True


def on(ctx_, db):
    """The queue's own switch: it waits while free space is under the floor."""
    return space_ok(previews_config.load(db))


def process(ctx_, job, run):
    """Make one video's sheets: `Done` with what was made, `Later` while space is short, or why not."""
    with ctx().read() as read:
        config = previews_config.load(read)
        video = read.get(Video, job.subject)
        if video is None or not video.visible or video.file is None:
            return Gone("not in the library")
        fingerprint, path = video.file.fingerprint, video.file.path
        probe = video.file.probe or {}
        duration = float(video.duration_s or probe.get("duration") or 0)
        shape = sheets.dar(library.display_shapes(read, [video]).get(video.id))
        if current(read.get(PreviewSheet, fingerprint), config, shape):
            return Done("not_needed")
    if not sheets.available():
        return Failed("ffmpeg isn’t installed here")
    source = ctx().media / path
    if not source.is_file():
        return Failed("the file is missing")
    if not space_ok(config):
        return Later(utcnow() + SPACE_WAIT, f"less than {config.floor_gb} GB free")
    tag = sheets.tag(config.width, config.every, shape)
    width = sheets.frame_width(config.width, probe.get("width"))
    run.progress(0, duration, force=True)
    try:
        made = sheets.make(source, fingerprint, tag, config.every, width, duration, run, shape)
    except (OSError, RuntimeError) as error:
        return Failed(str(error))
    if made is None:
        return Stopped()
    old_tag = None
    with ctx().write() as db:
        if not run.still_running(db):
            # Taken out of the queue while it ran: what it made isn't wanted.
            kept = db.get(PreviewSheet, fingerprint)
            if kept is None or kept.tag != tag:
                sheets.remove(fingerprint, tag)
            return Done("forgotten")
        record = db.get(PreviewSheet, fingerprint)
        # Sheets already at these settings (made again) leave the current totals; others weren't in them.
        same = record is not None and record.chosen == config.width and record.every == config.every
        previews_config.add_used(
            db,
            made.bytes - (record.bytes if record else 0),
            duration - (record.seconds if record else 0),
            made.bytes - (record.bytes if same else 0),
            duration - (record.seconds if same else 0),
        )
        if record is not None and record.tag != tag:
            old_tag = record.tag
        if record is None:
            record = PreviewSheet(fingerprint=fingerprint)
        record.tag, record.chosen, record.every = tag, config.width, config.every
        record.width, record.height, record.columns, record.rows = made.width, made.height, sheets.COLUMNS, sheets.ROWS
        record.count, record.sheets, record.bytes, record.seconds = made.count, made.sheets, made.bytes, duration
        record.made_at = utcnow()
        db.add(record)
    if old_tag:
        sheets.remove(fingerprint, old_tag)
    return Done(result={"frames": made.count, "bytes": made.bytes, "width": made.width})
