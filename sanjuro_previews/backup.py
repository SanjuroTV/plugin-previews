"""Seek previews' part of a backup: its settings, not the frames (maintainer, 2026-12-13). The frames can be made
again and would make every backup gigabytes bigger; a restore replaces everything, and the queue makes them again.
On or off is the plugin's state, which the backup keeps. Section version 1."""

from . import config as previews_config


def export(db, out):
    config = previews_config.load(db)
    out.json("settings.json", {"width": config.width, "every": config.every, "floor_gb": config.floor_gb})
    return {"settings": 1}


def replace(db, section):
    """Take a backup's settings; anything that isn't one of the choices keeps the default."""
    found = section.json("settings.json", {})
    previews_config.save(
        db,
        previews_config.choice(found.get("width"), previews_config.WIDTHS, previews_config.DEFAULT_WIDTH),
        previews_config.choice(found.get("every"), previews_config.EVERIES, previews_config.DEFAULT_EVERY),
        previews_config.choice(found.get("floor_gb"), previews_config.FLOORS, previews_config.DEFAULT_FLOOR),
    )
    return {"settings": 1}
