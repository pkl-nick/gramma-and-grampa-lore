"""
The family's photos: the slideshow behind the pages.

The browser turns each photo into a small upright JPEG before it is sent
(app/static/js/family.js), so what is kept here can be shown as it is.
"""

import hashlib
import random
import threading
from datetime import date, datetime, timedelta, timezone

from ..copilot.config import photo_path, photos_path
from ..shared_utils.blob_factory import delete_bytes, read_bytes, read_json, write_bytes, write_json

# What fills a computer screen. On a phone only the top row shows.
ROWS = 5
IN_A_ROW = 16

# The most photos that come by in one day. The others have their turn on another day.
IN_A_DAY = 60

# How long a photo counts as new.
NEW_FOR = timedelta(days=7)

_lock = threading.Lock()


def everything() -> list:
    """Every photo, newest first: {id, shape, added}, where shape is its width over its height."""
    return (read_json(photos_path()) or {"photos": []})["photos"]


def add(jpeg: bytes, shape: float) -> tuple:
    """Keep a photo. Returns it, and whether it is new. Its id comes from the picture itself,
    so when a big batch is cut short, picking the whole batch again adds only what is missing."""
    photo = {"id": hashlib.sha256(jpeg).hexdigest()[:16], "shape": round(shape, 3),
             "added": datetime.now(timezone.utc).date().isoformat()}
    write_bytes(photo_path(photo["id"]), jpeg, "image/jpeg")
    with _lock:
        photos = everything()
        is_new = all(known["id"] != photo["id"] for known in photos)
        if is_new:
            write_json(photos_path(), {"photos": [photo] + photos})
    return photo, is_new


def remove(photo_id: str) -> None:
    with _lock:
        write_json(photos_path(), {"photos": [photo for photo in everything() if photo["id"] != photo_id]})
    delete_bytes(photo_path(photo_id))


def read(photo_id: str):
    return read_bytes(photo_path(photo_id))


def for_day(day: str) -> list:
    """The rows of photos for one day, in an order that changes every day. All of them come by
    in the top row: first the ones added in the last week, so they see what you have been up
    to, then the others. The rows below fill the sides of a big screen, each starting
    somewhere else."""
    photos, week_ago = everything(), (date.fromisoformat(day) - NEW_FOR).isoformat()
    random.Random(day).shuffle(photos)
    photos.sort(key=lambda photo: photo["added"] <= week_ago)       # keeps the order within each half
    if len(photos) < ROWS:
        return [photos] if photos else []
    enough = len(photos) >= IN_A_ROW
    photos *= -(-IN_A_ROW // len(photos))       # go round again rather than leave a gap
    starts = [row * len(photos) // ROWS for row in range(ROWS)]
    rows = [photos[start:] + photos[:start] for start in starts]
    return [rows[0][:IN_A_DAY]] + [row[:IN_A_ROW] if enough else row for row in rows[1:]]
