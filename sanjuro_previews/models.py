"""Seek previews' table. Its migrations (`migrations/`) make it; uninstalling drops it."""

from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from sanjuro.plugin_api.models import Base


class PreviewSheet(Base):
    """A file's frames, by its fingerprint: a moved or renamed file keeps them, a replaced one is made again. The
    sheets are `<fingerprint>/<tag>/<n>.jpg` in the plugin's folder (`sheets.folder`), `columns` × `rows` frames of
    `width` × `height` each, one every `every` seconds, `count` frames in all. `chosen` is the width setting they
    were made for (a narrower file's frames are its own width), so a change of setting can tell them apart."""

    __tablename__ = "preview_sheets"

    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    tag: Mapped[str] = mapped_column(String(32))
    chosen: Mapped[int] = mapped_column(Integer)
    every: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    columns: Mapped[int] = mapped_column(Integer)
    rows: Mapped[int] = mapped_column(Integer)
    count: Mapped[int] = mapped_column(Integer)
    sheets: Mapped[int] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(Integer)
    # The length of video they cover, for the running totals (`config.MADE_S`).
    seconds: Mapped[float] = mapped_column(Float)
    made_at: Mapped[datetime] = mapped_column(DateTime)
