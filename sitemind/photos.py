"""Photo intake: store the image, run detection, keep the detections."""

from __future__ import annotations

import os
import uuid
from datetime import datetime

from PIL import Image, ImageOps

from . import db
from .detector import Detector

MAX_SIDE = 1600
THUMB_SIDE = 640
JPEG_QUALITY = 82


def exif_datetime(img: Image.Image) -> str | None:
    """Camera timestamp if the photo carries one."""
    try:
        exif = img.getexif()
        raw = exif.get(36867) or exif.get(306)  # DateTimeOriginal, DateTime
        if raw:
            dt = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
            return dt.strftime("%Y-%m-%dT%H:%M:%S")
    except Exception:
        return None
    return None


def _normalise(img: Image.Image) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return img


def process_image(img: Image.Image, *, project_id: int, work_item_id: int | None,
                  captured_at: str | None, location_label: str | None,
                  gps_lat: float | None, gps_lon: float | None,
                  original_name: str | None, note: str | None = None,
                  detector: Detector | None = None) -> int:
    """Store an image + its detections. Returns the new photo id."""
    detector = detector or Detector.get()
    img = _normalise(img)

    camera_time = captured_at or exif_datetime(img)
    captured = camera_time or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    stem = uuid.uuid4().hex[:16]
    filename = f"{stem}.jpg"
    thumb_name = f"{stem}_t.jpg"
    img.save(os.path.join(db.UPLOAD_DIR, filename), "JPEG", quality=JPEG_QUALITY, optimize=True)

    thumb = img.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS)
    thumb.save(os.path.join(db.THUMB_DIR, thumb_name), "JPEG", quality=78, optimize=True)

    dets = detector.predict(img)
    n_personnel = sum(1 for d in dets if d.category == "personnel")
    n_equipment = sum(1 for d in dets if d.category == "equipment")
    n_safety_gear = sum(1 for d in dets if d.category == "safety_gear")
    n_safety_risk = sum(1 for d in dets if d.category == "safety_risk")

    photo_id = db.execute(
        """INSERT INTO photos (project_id, work_item_id, filename, thumb_filename, original_name,
                               captured_at, uploaded_at, location_label, gps_lat, gps_lon,
                               width, height, n_detections, n_personnel, n_equipment,
                               n_safety_gear, n_safety_risk, model_version, note)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (project_id, work_item_id, filename, thumb_name, original_name, captured,
         datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), location_label, gps_lat, gps_lon,
         img.width, img.height, len(dets), n_personnel, n_equipment,
         n_safety_gear, n_safety_risk, detector.model_version, note),
    )
    if dets:
        db.executemany(
            """INSERT INTO detections (photo_id, class_name, label, category, confidence, x1, y1, x2, y2)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            [(photo_id, d.class_name, d.label, d.category, d.confidence, d.x1, d.y1, d.x2, d.y2) for d in dets],
        )
    return photo_id


def boxes_for_photo(photo) -> list[dict]:
    """Detection boxes as CSS percentages so the overlay scales with the image."""
    w = photo["width"] or 1
    h = photo["height"] or 1
    rows = db.query("SELECT * FROM detections WHERE photo_id = ? ORDER BY confidence DESC", (photo["id"],))
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "label": r["label"],
            "class_name": r["class_name"],
            "category": r["category"],
            "confidence": r["confidence"],
            "show_tag": r["confidence"] >= 0.45,
            "left": round(r["x1"] / w * 100, 2),
            "top": round(r["y1"] / h * 100, 2),
            "width": round((r["x2"] - r["x1"]) / w * 100, 2),
            "height": round((r["y2"] - r["y1"]) / h * 100, 2),
        })
    return out
