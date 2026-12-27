"""Seek previews' pages: the sheets the player shows (to anyone who may watch the video, with the web's cookie or
the API's token), and its Settings. Its queue's page, its panel and the worker's turns are the core's
(`plugin_api.queue`); this describes its jobs for them, and gives the watch page what to show
(`provides["previews"]`).

Reads: the settings by primary key, a file's sheets by fingerprint (the primary key), the queue's row by key.
"""

from flask import Blueprint, abort, current_app, request, send_file, url_for

from sanjuro.plugin_api.web import (
    edit_url, episode_code, render_template, saved, span, superuser_required, video_still, viewer_required,
    visible_video_or_404, window_text,
)  # fmt: skip
from . import config as previews_config, ctx, queue, sheets, worker
from .models import PreviewSheet

bp = Blueprint("previews", __name__, template_folder="templates")
# A sheet's address changes whenever it's made again (`sheets.version`, its `v`), so browsers may keep one a long time.
SHEET_MAX_AGE = 30 * 24 * 3600


def previews(ctx_, db, videos):
    """For the watch page and the API: each video's sheets, when it has some (`sheets.describe`). The videos' files
    are loaded with them; the sheets are read by fingerprint, one primary-key seek each."""
    found = {}
    for video in videos:
        if video.file is None:
            continue
        record = db.get(PreviewSheet, video.file.fingerprint)
        if record is not None and sheets.present(record):
            found[video.id] = sheets.describe(record, video.id)
    return found


@bp.get("/<video:video_id>/<tag>/<int:number>.jpg")
@viewer_required
def sheet(video_id, tag, number):
    db = ctx().db()
    video = visible_video_or_404(db, video_id)
    record = db.get(PreviewSheet, video.file.fingerprint) if video.file is not None else None
    if record is None or record.tag != tag or request.args.get("v") != sheets.version(record):
        abort(404)
    if not 1 <= number <= record.sheets:
        abort(404)
    path = sheets.sheet_path(record, number)
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg", max_age=SHEET_MAX_AGE, conditional=True)


# The queue page (the core's) and Plugins › Manage


def describe(ctx_, db, jobs):
    """How the queue page shows each video: its series and episode, its title, its still, its length."""
    from sanjuro.plugin_api.library import videos_for
    from sanjuro.plugin_api.queue import Shown

    videos = {v.id: v for v in videos_for(db, [j.subject for j in jobs])}
    shown = {}
    for job in jobs:
        video = videos.get(job.subject)
        if video is None:
            continue
        title = f"{video.series.title} · {episode_code(video)} · {video.title}" if video.series else video.title
        length = job.weight or video.duration_s or 0
        shown[job.id] = Shown(title, image=video_still(video), note=span(length) if length else "", link=edit_url("video", video.id))
    return shown


def megabytes(count):
    return f"{count / 1e6:.1f} MB" if count >= 100_000 else f"{max(1, round(count / 1e3))} KB"


def gigabytes(count):
    return f"{count / 1e9:.1f} GB" if count >= 1e8 else megabytes(count)


def outcome_text(ctx_, job):
    """What a finished video made, and whether it's a problem."""
    found = job.result or {}
    if job.outcome == "done" and found:
        return f"{found.get('frames', 0):,} frames · {megabytes(found.get('bytes', 0))}", False
    if job.outcome == "not_needed":
        return "already made", False
    if job.outcome == "forgotten":
        return "no longer wanted", False
    return None


def status_line(ctx_, db):
    """Plugins › Manage's line: what's waiting and the space used; a warning while free space is under the floor."""
    config = previews_config.load(db)
    s = queue.handle().status(db)
    parts = [f"{s.queued:,} waiting" if s.queued else "Nothing waiting", f"{gigabytes(config.used)} used"]
    warning = None if worker.space_ok(config) else f"Waiting for space: less than {config.floor_gb} GB is free"
    return " · ".join(parts), warning


# Settings (admins)


def _form_choice(name, choices, default):
    return previews_config.choice(request.form.get(name), choices, default)


@bp.route("/settings", methods=["GET", "POST"])
@superuser_required
def settings():
    db = ctx().db()
    config = previews_config.load(db)
    if request.method == "POST":
        width = _form_choice("width", previews_config.WIDTHS, config.width)
        every = _form_choice("every", previews_config.EVERIES, config.every)
        floor_gb = _form_choice("floor_gb", previews_config.FLOORS, config.floor_gb)
        db.rollback()
        with ctx().write() as writing:
            previews_config.save(writing, width, every, floor_gb)
            if (width, every) != (config.width, config.every):
                # Every video's frames are made again: the walk queues them all, from the start, tonight. What's
                # been made at these settings starts from nothing.
                queue.handle().restart_walk(writing, "library")
                previews_config.reset_now(writing)
        return saved(url_for("previews.settings"), message="Saved.")
    status = queue.handle().status(db)
    # Each video once: made at these settings, or waiting for them.
    hours = (config.now_made_s + status.queued_weight) / 3600
    try:
        free = worker.free_bytes()
    except OSError:
        free = None
    return render_template(
        "previews/settings.html",
        config=config,
        widths=[(w, previews_config.estimate(config, 1, width=w)) for w in previews_config.WIDTHS],
        everies=[(e, previews_config.estimate(config, 1, every=e)) for e in previews_config.EVERIES],
        floors=previews_config.FLOORS,
        total=previews_config.estimate(config, hours),
        hours=hours,
        free=free,
        gigabytes=gigabytes,
        window=window_text(config),
        available=sheets.available(),
        nightly=bool(current_app.config.get("NIGHTLY")),
        defaults=(previews_config.DEFAULT_WIDTH, previews_config.DEFAULT_EVERY),
    )

