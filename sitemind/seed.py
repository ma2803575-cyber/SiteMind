"""
Demo seed: one realistic project, a schedule, two weeks of site photos and the
progress history behind them.

Everything the seed writes into `photos` and `detections` is produced by running
the real detector on the real files in sample_photos/. The schedule dates and the
reported progress percentages are invented, which is normal for a demo: they
stand in for what a site engineer would enter. The README says so too.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from PIL import Image

from . import analytics, db, photos, report

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_DIR = os.path.join(ROOT, "sample_photos")

PROJECT = {
    "name": "Minya Ring Road - Package 2",
    "code": "MRR-P2",
    "location": "Minya, Egypt",
    "description": "8.4 km dual carriageway upgrade: earthworks, drainage, asphalt and finishing. "
                   "Site photos come in from the engineer's phone every working day.",
}

# key, name, weight %, planned start offset, planned end offset (days from project start), reported %
WORK_ITEMS = [
    ("setup",     "Site setup & traffic diversion", 5,   0,  20, 100.0, 3),
    ("earthworks", "Earthworks & subgrade",         20,  10, 55, 100.0, 6),
    ("subbase",   "Sub-base & base course",         18,  40, 85, 34.0, 4),
    ("drainage",  "Drainage & utilities",           12,  50, 95, 24.0, 2),
    ("asphalt",   "Asphalt paving - main carriageway", 25, 55, 120, 7.0, 5),
    ("kerbs",     "Kerbs, retaining walls & shoulders", 10, 95, 130, 0.0, 4),
    ("markings",  "Markings, signage & handover",   10, 125, 150, 0.0, 3),
]

# days_ago, file, work item key, location label, note
PHOTOS = [
    (13, "08_workers_seychelles.jpg", "subbase", "Ch. 1+200 - northbound", "Sub-base layer under compaction"),
    (12, "03_subgrade_crew_tea_estate.jpg", "subbase", "Ch. 1+200 - northbound", "Crew laying base course"),
    (11, "14_earthworks_crew.jpg", "earthworks", "Ch. 0+400 - access road", "Backfilling and compaction"),
    (9,  "04_subgrade_crew_tea_estate_2.jpg", "subbase", "Ch. 1+600 - southbound", "Base course, second section"),
    (8,  "09_third_street_site.jpg", "drainage", "Ch. 2+100 - culvert", "Culvert excavation"),
    (6,  "05_crew_and_machine.jpg", "subbase", "Ch. 1+800 - northbound", "Base course finishing"),
    (5,  "12_excavator_and_truck.jpg", "drainage", "Ch. 2+400 - drain trench", "Excavator and truck on the drain line"),
    (3,  "06_crew_survey.jpg", "subbase", "Ch. 2+000 - southbound", "Level check before asphalt"),
    (2,  "10_site_and_crane.jpg", "asphalt", "Ch. 2+600 - plant area", "Paving plant mobilising"),
    (1,  "02_road_crew_knife_river.jpg", "asphalt", "Ch. 2+600 - northbound", "Trial paving section"),
    (0,  "01_road_crew_paving_mp33.jpg", "asphalt", "Ch. 2+600 - northbound", "Paving train working"),
    (0,  "11_crew_and_crane.jpg", "drainage", "Ch. 2+900 - culvert", "Precast units arriving"),
]


def seed(verbose: bool = True) -> None:
    db.init_db()
    db.execute("DELETE FROM projects")
    today = db.today()
    project_start = today - timedelta(days=60)

    project_id = db.execute(
        """INSERT INTO projects (name, code, location, start_date, end_date, description)
           VALUES (?,?,?,?,?,?)""",
        (PROJECT["name"], PROJECT["code"], PROJECT["location"],
         project_start.isoformat(), (project_start + timedelta(days=170)).isoformat(),
         PROJECT["description"]),
    )
    if verbose:
        print(f"project #{project_id}  {PROJECT['name']}  (day 60 of 170)")

    item_ids = {}
    for key, name, weight, off_s, off_e, pct, crew in WORK_ITEMS:
        wid = db.execute(
            """INSERT INTO work_items (project_id, name, category, weight, planned_start, planned_end,
                                       actual_pct, crew_planned, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (project_id, name, key, weight,
             (project_start + timedelta(days=off_s)).isoformat(),
             (project_start + timedelta(days=off_e)).isoformat(),
             pct, crew, datetime.now().strftime("%Y-%m-%dT%H:%M:%S")),
        )
        item_ids[key] = wid
        # Weekly progress history behind the reported figure, so the S-curve is not a straight line.
        steps = 6
        for i in range(steps):
            frac = (i + 1) / steps
            day = project_start + timedelta(days=int(60 * frac))
            if day > today:
                break
            value = round(pct * (frac ** 1.15), 1)
            db.execute(
                "INSERT INTO progress_updates (work_item_id, pct, note, created_at) VALUES (?,?,?,?)",
                (wid, value, "weekly progress update", day.isoformat() + "T17:00:00"),
            )

    from .detector import Detector
    detector = Detector.get()

    for days_ago, fname, key, label, note in PHOTOS:
        path = os.path.join(SAMPLE_DIR, fname)
        if not os.path.exists(path):
            print(f"  missing sample photo {fname}, run scripts/fetch_sample_photos.py")
            continue
        captured = (today - timedelta(days=days_ago)).isoformat() + "T09:30:00"
        with Image.open(path) as im:
            pid = photos.process_image(
                im, project_id=project_id, work_item_id=item_ids[key],
                captured_at=captured, location_label=label,
                gps_lat=None, gps_lon=None, original_name=fname, note=note,
                detector=detector,
            )
        row = db.query_one("SELECT n_personnel, n_equipment FROM photos WHERE id = ?", (pid,))
        if verbose:
            print(f"  photo {fname:42s} -{days_ago:2d}d  {row['n_personnel']} workers, {row['n_equipment']} equipment")

    # Alerts for the last week of evidence, then the day reports.
    # A week of alert history: the engineer cleared the older ones, today's are open.
    for days_ago in range(7, 0, -1):
        analytics.evaluate_alerts(project_id, today - timedelta(days=days_ago))
    db.execute(
        "UPDATE alerts SET acknowledged = 1 WHERE date(created_at) < ?",
        (today.isoformat(),),
    )
    analytics.evaluate_alerts(project_id, today)
    for days_ago in range(3, -1, -1):
        report.build(project_id, today - timedelta(days=days_ago))

    counts = db.query_one(
        """SELECT (SELECT COUNT(*) FROM photos) AS photos,
                  (SELECT COUNT(*) FROM detections) AS detections,
                  (SELECT COUNT(*) FROM alerts) AS alerts"""
    )
    if verbose:
        print(f"seeded: {counts['photos']} photos, {counts['detections']} detections, {counts['alerts']} alerts")


if __name__ == "__main__":
    seed()
