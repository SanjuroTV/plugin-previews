"""Seek previews: making a video's sheets with ffmpeg (exact frames, never wider than the file), the running totals,
the watch page's and the API's `previews` and who may fetch a sheet, the settings (choices only, a change remakes
every video and drops the old sheets), waiting for free space, the queue's signals and walk, its part of a backup,
and that every read is keyed. `tests` is Sanjuro's own (README.md): what's here is only this plugin's."""

import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from sanjuro.db import get_db, write_transaction
from sanjuro.models import Video, utcnow
from sanjuro.plugin_host import lifecycle
from sanjuro.queues import Done, Later, Stopped, registry, store

from sanjuro_previews import QUEUE, backup, config as pc, queue, sheets, signals, walk, worker
from sanjuro_previews.models import PreviewSheet
from tests.conftest import PASSWORD
from tests.library_helpers import add_video
from tests.queue_helpers import job_of, run_once
from tests.test_library_web import library, ref  # noqa: F401  (the fixture)

KEY = "previews.videos"
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


@pytest.fixture
def installed(library):  # noqa: F811
    with library.app_context():
        lifecycle.install("previews")
    return library


def clip(folder, name="Clip/clip.mp4", seconds=25, size="320x180"):
    """A real video: `seconds` of a test pattern, H.264."""
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size={size}:rate=24",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "48", str(path)],
        check=True,
    )  # fmt: skip
    return name


def add_clip(app, name="Clip/clip.mp4", seconds=25, width=320, height=180):
    """A video for a clip in the library's media folder, with what the scan would have read of it."""
    clip(app.config["CONTENT_DIR"], name, seconds, f"{width}x{height}")
    with write_transaction() as w:
        video = add_video(w, name, "Clip")
        video.duration_s = float(seconds)
        video.file.probe = {"duration": float(seconds), "width": width, "height": height}
        return video.id


def jobs(db):
    return store.page(db, KEY)


# Pieces


def test_frames_are_never_wider_than_the_file():
    assert sheets.frame_width(240, 640) == 240
    assert sheets.frame_width(480, 320) == 320
    assert sheets.frame_width(320, 427) == 320
    assert sheets.frame_width(480, 427) == 426  # even, as JPEG wants
    assert sheets.frame_width(240, None) == 240
    assert sheets.tag(240, 10) == "w240e10"


def test_settings_are_choices_only(installed):
    with installed.app_context(), write_transaction() as w:
        assert (pc.load(w).width, pc.load(w).every, pc.load(w).floor_gb) == (240, 10, 10)
        pc.save(w, 999, 7, 3)
        config = pc.load(w)
        assert (config.width, config.every, config.floor_gb) == (240, 10, 10)
        pc.save(w, 480, 5, 20)
        config = pc.load(w)
        assert (config.width, config.every, config.floor_gb) == (480, 5, 20)
        assert pc.estimate(config, 2, width=240) * 4 == pytest.approx(pc.estimate(config, 2), rel=0.01)
        # Estimates go by what's been made at the current settings, never by sheets made at others.
        pc.add_used(w, 50_000_000, 3600, 50_000_000, 3600)
        assert pc.per_hour(pc.load(w)) == 50_000_000
        pc.reset_now(w)
        config = pc.load(w)
        assert config.used == 50_000_000 and pc.per_hour(config) == pc.BYTES_PER_HOUR * 4 * 2


def test_frames_are_made_at_a_corrected_shape():
    assert sheets.tag(240, 10, "4/3") == "w240e10s4x3"
    assert sheets.dar((640, 480)) == "4/3"
    assert "setdar=4/3,scale=240:trunc(ow/dar/2)*2,setsar=1" in " ".join(sheets.command("in.mp4", Path("out"), 10, 240, "4/3"))
    assert "scale=240:-2" in " ".join(sheets.command("in.mp4", Path("out"), 10, 240))


def test_a_video_that_fails_is_tried_again():
    assert (QUEUE.attempts, QUEUE.backoff_s, QUEUE.retry_failed_days) == (3, (3600, 86400), 14)


# Making them


@needs_ffmpeg
def test_a_video_gets_its_sheets_and_the_player_its_description(installed, tmp_path):
    app = installed
    with app.app_context():
        video_id = add_clip(app, seconds=25)
        with write_transaction() as w:
            queue.enqueue(w, [(video_id, "new")])
        job, outcome = run_once(KEY)
        assert isinstance(outcome, Done) and outcome.result["frames"] == 3 and outcome.result["width"] == 240
        db = get_db()
        db.rollback()
        video = db.get(Video, video_id)
        record = db.get(PreviewSheet, video.file.fingerprint)
        assert (record.width, record.height, record.every, record.count, record.sheets) == (240, 136, 10, 3, 1)
        assert sheets.sheet_path(record, 1).is_file()
        assert sheets.jpeg_size(sheets.sheet_path(record, 1)) == (2400, 1360)
        config = pc.load(db)
        assert config.used == record.bytes and config.made_s == 25.0
        # Made already: queued again, it's done without ffmpeg.
        with write_transaction() as w:
            assert queue.enqueue(w, [(video_id, "watching")]) == 0
    public = ref(app, "video", video_id)
    page = app.bob.get(f"/watch/{public}").data.decode()
    assert "data-previews=" in page and "data-vp-frame" in page
    token = app.test_client().post("/api/v1/session", json={"identifier": "bob@example.com", "password": PASSWORD}).json["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    found = app.test_client().get(f"/api/v1/videos/{public}", headers=bearer).get_json()["previews"]
    assert {k: found[k] for k in ("width", "height", "every", "columns", "rows", "count")} == {
        "width": 240, "height": 136, "every": 10, "columns": 10, "rows": 10, "count": 3,
    }  # fmt: skip
    (address,) = found["sheets"]
    assert address.startswith(f"/plugins/previews/{public}/w240e10/1.jpg?v=")
    # The web's cookie and the API's token fetch it; nobody signed in doesn't.
    assert app.bob.get(address).data[:2] == b"\xff\xd8"
    assert app.test_client().get(address, headers=bearer).status_code == 200
    assert app.test_client().get(address).status_code in (302, 401)
    assert app.bob.get(address.replace("w240e10", "w320e10")).status_code == 404
    assert app.bob.get(address.replace("1.jpg", "2.jpg")).status_code == 404
    assert app.bob.get(address.split("?")[0] + "?v=old").status_code == 404
    # Made again at the same settings, a sheet has a new address, so no browser keeps the old frames.
    with app.app_context():
        with write_transaction() as w:
            w.get(PreviewSheet, w.get(Video, video_id).file.fingerprint).made_at = utcnow() + timedelta(minutes=1)
    again = app.test_client().get(f"/api/v1/videos/{public}", headers=bearer).get_json()["previews"]["sheets"][0]
    assert again != address and app.bob.get(again).status_code == 200 and app.bob.get(address).status_code == 404
    # Turned off, the player gets nothing and the sheets aren't served.
    with app.app_context():
        lifecycle.disable("previews")
    assert app.test_client().get(f"/api/v1/videos/{public}", headers=bearer).get_json()["previews"] is None
    assert "data-previews=" not in app.bob.get(f"/watch/{public}").data.decode()
    assert app.bob.get(address).status_code == 404


@needs_ffmpeg
def test_a_narrow_file_keeps_its_own_width(installed):
    with installed.app_context():
        with write_transaction() as w:
            pc.save(w, 480, 10, 10)
        video_id = add_clip(installed, "Small/small.mp4", seconds=12, width=320, height=240)
        with write_transaction() as w:
            queue.enqueue(w, [(video_id, "new")])
        _job, outcome = run_once(KEY)
        assert outcome.result["width"] == 320
        db = get_db()
        db.rollback()
        record = db.get(PreviewSheet, db.get(Video, video_id).file.fingerprint)
        assert (record.width, record.height, record.chosen) == (320, 240, 480)


@needs_ffmpeg
def test_new_settings_make_them_again_and_drop_the_old(installed):
    app = installed
    with app.app_context():
        video_id = add_clip(app, seconds=25)
        with write_transaction() as w:
            queue.enqueue(w, [(video_id, "new")])
        run_once(KEY)
        db = get_db()
        db.rollback()
        fingerprint = db.get(Video, video_id).file.fingerprint
        old = sheets.folder(fingerprint, "w240e10")
        assert old.is_dir()
        used = pc.load(db).used
    response = app.alice.post("/plugins/previews/settings", data={"width": "160", "every": "5", "floor_gb": "10"})
    assert response.status_code == 302
    with app.app_context():
        db = get_db()
        db.rollback()
        config = pc.load(db)
        assert (config.width, config.every) == (160, 5)
        # The walk starts over; until then the old frames still show.
        bound = registry.get(KEY)
        assert next(w for w in bound.spec.walks).name == "library"
        assert app.bob.get(f"/watch/{ref(app, 'video', video_id)}").data.decode().count("w240e10") == 1
        with write_transaction() as w:
            assert queue.enqueue(w, [(video_id, "library")]) == 1
        run_once(KEY)
        db.rollback()
        record = db.get(PreviewSheet, fingerprint)
        assert (record.tag, record.width, record.every, record.count) == ("w160e5", 160, 5, 5)
        assert not old.exists() and sheets.folder(fingerprint, "w160e5").is_dir()
        config = pc.load(db)
        assert config.used == record.bytes != used and config.made_s == 25.0
        assert (config.now_used, config.now_made_s) == (record.bytes, 25.0)


@needs_ffmpeg
def test_stopping_keeps_nothing(installed, monkeypatch):
    with installed.app_context():
        video_id = add_clip(installed, seconds=25)
        with write_transaction() as w:
            queue.enqueue(w, [(video_id, "new")])
        monkeypatch.setattr("tests.queue_helpers.Unstopped.should_stop", lambda self: True)
        _job, outcome = run_once(KEY)
        assert isinstance(outcome, Stopped)
        db = get_db()
        db.rollback()
        fingerprint = db.get(Video, video_id).file.fingerprint
        assert db.get(PreviewSheet, fingerprint) is None
        assert not any(sheets.folder(fingerprint).glob("**/*.jpg")) if sheets.folder(fingerprint).exists() else True
        assert job_of(db, KEY, video_id).state == "queued"


def test_the_queue_waits_for_free_space(installed, monkeypatch):
    with installed.app_context():
        with write_transaction() as w:
            video_id = add_video(w, "Clip/none.mp4", "No file").id
            queue.enqueue(w, [(video_id, "new")])
        db = get_db()
        assert worker.on(None, db)
        monkeypatch.setattr(worker, "free_bytes", lambda: 1_000_000_000)
        assert not worker.on(None, db)
        from sanjuro_previews import web

        line, warning = web.status_line(None, db)
        assert "1 waiting" in line and "less than 10 GB" in warning
        installed.config["CONTENT_DIR"] = str(Path(installed.config["CONTENT_DIR"]))
        (Path(installed.config["CONTENT_DIR"]) / "Clip").mkdir(exist_ok=True)
        (Path(installed.config["CONTENT_DIR"]) / "Clip/none.mp4").write_bytes(b"x")
        _job, outcome = run_once(KEY)
        assert isinstance(outcome, Later) and "10 GB" in outcome.why


# What queues them


def test_signals_queue_what_needs_frames(installed):
    with installed.app_context(), write_transaction() as w:
        a = add_video(w, "Sig/a.mp4", "A")
        b = add_video(w, "Sig/b.mp4", "B")
        signals.on_new_videos(w, [a.id])
        signals.on_progress(w, b, first=True)
        signals.on_progress(w, a, first=False)
        reasons = {j.subject: j.reason for j in jobs(w)}
        assert reasons[b.id] == "watching" and reasons[a.id] == "new"
        signals.on_progress(w, a, first=True)
        assert job_of(w, KEY, a.id).reason == "watching"
        w.add(PreviewSheet(fingerprint=b.file.fingerprint, tag="w240e10", chosen=240, every=10, width=240, height=135,
                           columns=10, rows=10, count=1, sheets=1, bytes=1, seconds=1, made_at=a.added_at))  # fmt: skip
        w.flush()
        sheets.folder(b.file.fingerprint, "w240e10").mkdir(parents=True)
        assert queue.needing(w, [a, b]) == {a.id}
        # The walk queues the same way: only what has no frames at these settings.
        assert [i.id for i in walk.rows(None, w, [a.id, b.id])] == [a.id]


def test_its_backup_keeps_the_settings(installed):
    class Out:
        def __init__(self):
            self.files = {}

        def json(self, name, data):
            self.files[name] = data

    class Section:
        def __init__(self, files):
            self.files = files

        def json(self, name, default=None):
            return self.files.get(name, default)

    with installed.app_context(), write_transaction() as w:
        pc.save(w, 320, 20, 50)
        out = Out()
        backup.export(w, out)
        assert out.files == {"settings.json": {"width": 320, "every": 20, "floor_gb": 50}}
        pc.save(w, 160, 5, 5)
        backup.replace(w, Section(out.files))
        config = pc.load(w)
        assert (config.width, config.every, config.floor_gb) == (320, 20, 50)
        backup.replace(w, Section({"settings.json": {"width": 7}}))
        assert pc.load(w).width == 240


def test_the_settings_page(installed):
    page = installed.alice.get("/plugins/previews/settings").data.decode()
    assert 'name="width" value="240" checked' in page and 'name="every" value="10" checked' in page
    assert "Backups keep these settings, not the frames" in page
    assert installed.bob.get("/plugins/previews/settings").status_code in (302, 403, 404)
    queue_page = installed.alice.get("/plugins/previews/queue")
    assert queue_page.status_code == 200 and "Seek previews" in queue_page.data.decode()
    manage = installed.alice.get("/admin/plugins").data.decode()
    assert "Seek previews" in manage and "Nothing waiting" in manage


def test_reads_are_keyed(installed):
    with installed.app_context():
        db = get_db()
        statements = {
            "sheets": "SELECT * FROM preview_sheets WHERE fingerprint = 'x'",
            "files": "SELECT id, fingerprint FROM media_files WHERE id IN (1, 2)",
            "batch": "SELECT * FROM preview_sheets WHERE fingerprint IN ('x', 'y')",
            "first episodes": "SELECT id FROM videos WHERE series_id = 1 AND visible = 1 ORDER BY season_no, episode_no, id LIMIT 3",
        }
        for name, sql in statements.items():
            steps = [row[3] for row in db.execute(text("EXPLAIN QUERY PLAN " + sql))]
            assert not any(s.startswith("SCAN") or "TEMP B-TREE" in s for s in steps), (name, steps)
