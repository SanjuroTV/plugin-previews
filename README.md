# Seek previews for Sanjuro

Shows a small frame of the video above the time when someone points at the player's bar or drags it, so they can see where
they're going.

The frames are made ahead of time with ffmpeg, at night or while nobody's watching, and kept in Sanjuro's data folder: about
1 MB for an hour of video. Your files are only read. In its settings, an admin chooses how wide the frames are, how often one is
taken, and how much free space to always leave.

## Installing it

In Sanjuro, an admin installs it from **Library → Plugins → Browse**.

## What's here

| Path | What it is |
|---|---|
| `sanjuro_previews/__init__.py` | Its manifest (`PLUGIN`): everything it does and uses. |
| `sanjuro_previews/sheets.py` | Making a video's frames, kept as sheets of many frames, and what the player is told about them. |
| `sanjuro_previews/config.py` | Its settings, and the space used so far. |
| `sanjuro_previews/queue.py`, `signals.py`, `walk.py` | Which videos wait for their frames, and what moves one up. |
| `sanjuro_previews/worker.py` | Making one video's. |
| `sanjuro_previews/web.py` | Its settings page, and the addresses of the sheets. |
| `sanjuro_previews/backup.py` | Its part of a backup: the settings, not the frames. |
| `tests/` | Its tests, which run on Sanjuro's own test server. |

## Working on it

With a checkout of Sanjuro beside this one:

```
cd path/to/sanjuro
SANJURO_PLUGIN_PATH=path/to/plugin-previews bin/dev run
bin/dev test-plugin path/to/plugin-previews
```

## Releasing

1. Change `VERSION` in `sanjuro_previews/__init__.py`, and commit.
2. Tag the commit `v` and the version (`v1.0.1`), and push the tag.

The release's notes are the titles of the pull requests since the one before that changed the plugin itself. People read
them when they're offered the update, so write those titles for them.

The **Release** workflow makes `previews-<version>.zip` and publishes the release with it attached. Sanjuro's list of plugins
has it within about an hour.

## Licence

Apache License 2.0: see `LICENSE`.
