"""A video's sheets of frames: making them with ffmpeg, where they're kept, and what the player is told about them.

Frames are taken by decoding the video, skipping what can be skipped (`DECODE`: the frames no other frame is built
from, and the deblocking filter), which gives the same pictures as a full decode at preview sizes in 55–60% of its
time (Sanjuro’s docs/plans/2026-12-13-15-01-12-seek-previews.md, "Measurements"). An `fps` filter keeps one every `every`
seconds, from 0: the last frame at or before each time (`round=up`; `near` would keep the last one before the
halfway point, seconds late). They're scaled to the width and tiled `COLUMNS` × `ROWS` to a sheet, the last padded.

Sheets live in the plugin's folder, `<key>/<tag>/<n>.jpg`: `key` stands for the file's fingerprint, and `tag` for
the settings they were made with, so new ones are written beside the old and the old go once the new are recorded.
"""

import hashlib
import math
import shutil
from dataclasses import dataclass
from pathlib import Path

from flask import url_for

from sanjuro.plugin_api import run_child
from . import ctx

COLUMNS = 10
ROWS = 10
QUALITY = "5"
DECODE = ["-skip_frame", "noref", "-skip_loop_filter", "all", "-flags2", "fast"]
# Sheets are written here first, then moved into place whole.
PARTIAL = ".partial"


def available():
    return shutil.which("ffmpeg") is not None


def tag(chosen, every, dar=None):
    """The folder of sheets made for a width setting and an interval, and the shape a plugin shows the picture at
    when it corrects the file's own (`dar`, "4/3": Touch-ups), so a change of shape makes them again."""
    return f"w{chosen}e{every}" + (f"s{dar.replace('/', 'x')}" if dar else "")


def dar(size):
    """An ffmpeg ratio ("4/3") for a `(width, height)` from `library.display_shapes`, or None."""
    if not size:
        return None
    width, height = int(size[0]), int(size[1])
    if width <= 0 or height <= 0:
        return None
    common = math.gcd(width, height)
    return f"{width // common}/{height // common}"


def key(fingerprint):
    """A folder name for a file's fingerprint, whatever characters it has."""
    return hashlib.sha256(fingerprint.encode()).hexdigest()[:40]


def folder(fingerprint, tag_=None):
    path = ctx().files / key(fingerprint)
    return path / tag_ if tag_ else path


def frame_width(chosen, file_width):
    """The chosen width, or the file's own when it's narrower: never wider than the file. Even, as JPEG wants."""
    width = min(chosen, int(file_width)) if file_width else chosen
    return max(2, width - width % 2)


def jpeg_size(path):
    """`(width, height)` of a JPEG, from its frame header, or None."""
    data = Path(path).read_bytes()[:65536]
    i = 2
    while i + 9 < len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            return int.from_bytes(data[i + 7 : i + 9], "big"), int.from_bytes(data[i + 5 : i + 7], "big")
        i += 2 + int.from_bytes(data[i + 2 : i + 4], "big")
    return None


def command(source, out, every, width, shape=None):
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    # At a corrected shape (`shape`, "4/3"), frames are drawn at it rather than at the stored frame's.
    scale = f"setdar={shape},scale={width}:trunc(ow/dar/2)*2,setsar=1" if shape else f"scale={width}:-2"
    video_filter = f"fps=1/{every}:round=up,{scale},tile={COLUMNS}x{ROWS}"
    found = [
        ffmpeg, "-nostdin", "-v", "error", *DECODE, "-i", str(source), "-an", "-sn", "-dn",
        "-vf", video_filter, "-fps_mode", "vfr", "-q:v", QUALITY, "-progress", "pipe:1", "-nostats", str(out / "%03d.jpg"),
    ]  # fmt: skip
    return (["nice", "-n", "19"] if shutil.which("nice") else []) + found


@dataclass
class Made:
    tag: str
    width: int
    height: int
    count: int
    sheets: int
    bytes: int


def make(source, fingerprint, tag_, every, width, duration, run, shape=None):
    """Make a file's sheets into their folder. `Made`, or None when the queue asked it to stop. Raises
    RuntimeError when ffmpeg fails or makes nothing."""
    partial = folder(fingerprint, PARTIAL + tag_)
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)

    def on_line(line):
        if line.startswith("out_time_us=") and duration:
            try:
                at = int(line.split("=", 1)[1]) / 1e6
            except ValueError:
                return
            run.progress(min(at, duration), duration)

    try:
        lines = run_child(command(source, partial, every, width, shape), run.should_stop, on_line)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    if lines is None:
        shutil.rmtree(partial, ignore_errors=True)
        return None
    sheets = sorted(partial.glob("*.jpg"))
    size = jpeg_size(sheets[0]) if sheets else None
    if not sheets or size is None:
        shutil.rmtree(partial, ignore_errors=True)
        raise RuntimeError("ffmpeg made no frames")
    per = COLUMNS * ROWS
    # One frame for each time before the end: 0, `every`, …
    expected = max(1, math.ceil((duration or 0) / every - 1e-6))
    count = max((len(sheets) - 1) * per + 1, min(len(sheets) * per, expected))
    target = folder(fingerprint, tag_)
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)
    return Made(
        tag=tag_, width=size[0] // COLUMNS, height=size[1] // ROWS, count=count, sheets=len(sheets),
        bytes=sum(p.stat().st_size for p in target.glob("*.jpg")),
    )  # fmt: skip


def remove(fingerprint, tag_):
    """Delete one set of a file's sheets (once others replace them), and its folder when that was the last."""
    shutil.rmtree(folder(fingerprint, tag_), ignore_errors=True)
    try:
        folder(fingerprint).rmdir()
    except OSError:
        pass


def present(record):
    return folder(record.fingerprint, record.tag).is_dir()


def sheet_path(record, number):
    return folder(record.fingerprint, record.tag) / f"{number:03d}.jpg"


def version(record):
    """What a sheet's address carries so a remade one has a new address: the file, and when they were made (the
    settings are its tag). Browsers may then keep a sheet as long as they like."""
    return hashlib.sha256(f"{record.fingerprint}:{record.made_at.isoformat()}".encode()).hexdigest()[:12]


def describe(record, video_id):
    """What the player is told: the frames' size and spacing, and each sheet's address."""
    return {
        "width": record.width,
        "height": record.height,
        "every": record.every,
        "columns": record.columns,
        "rows": record.rows,
        "count": record.count,
        "sheets": [url_for("previews.sheet", video_id=video_id, tag=record.tag, number=n, v=version(record)) for n in range(1, record.sheets + 1)],
    }
