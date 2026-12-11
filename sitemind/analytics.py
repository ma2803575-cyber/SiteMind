"""
Site statistics, alert rules and risk scoring for a project.

Everything in here is computed from what is actually in the database: photos,
detections, work items, schedule dates. The only simulated part is the
risk model's training data (see risk.py).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from . import db, risk


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def photo_stats_for_item(work_item_id: int, end: date, days: int) -> dict:
    """Detection counts for one work item over a window of `days` ending on `end` (inclusive)."""
    start = end - timedelta(days=days - 1)
    rows = db.query(
        """SELECT p.id, p.n_personnel, p.n_equipment, p.n_detections
           FROM photos p
           WHERE p.work_item_id = ? AND date(p.captured_at) BETWEEN ? AND ?""",
        (work_item_id, start.isoformat(), end.isoformat()),
    )
    photos = len(rows)
    personnel = sum(r["n_personnel"] or 0 for r in rows)
    equipment = sum(r["n_equipment"] or 0 for r in rows)
    return {
        "photos": photos,
        "personnel": personnel,
        "equipment": equipment,
        "personnel_per_photo": (personnel / photos) if photos else 0.0,
        "equipment_per_photo": (equipment / photos) if photos else 0.0,
    }


def last_photo_date(work_item_id: int, end: date) -> date | None:
    row = db.query_one(
        "SELECT MAX(date(captured_at)) AS d FROM photos WHERE work_item_id = ? AND date(captured_at) <= ?",
        (work_item_id, end.isoformat()),
    )
    if row and row["d"]:
        return _d(row["d"])
    return None


def open_alerts_for_item(work_item_id: int) -> int:
    row = db.query_one(
        "SELECT COUNT(*) AS c FROM alerts WHERE work_item_id = ? AND acknowledged = 0",
        (work_item_id,),
    )
    return row["c"] if row else 0


def item_status(item, on: date) -> str:
    """not_started / complete / active - only active items get a risk score."""
    start = _d(item["planned_start"])
    if on < start:
        return "not_started"
    if (item["actual_pct"] or 0) >= 99.5:
        return "complete"
    return "active"


def item_features(item, on: date) -> dict:
    """The feature vector the risk model expects, built from stored evidence."""
    planned = db.planned_pct(item["planned_start"], item["planned_end"], on)
    actual = item["actual_pct"]
    this_week = photo_stats_for_item(item["id"], on, 7)
    prev_week = photo_stats_for_item(item["id"], on - timedelta(days=7), 7)

    crew_planned = max(item["crew_planned"] or 0, 1)
    crew_ratio = this_week["personnel"] / max(this_week["photos"], 1) / crew_planned
    prev_rate = prev_week["personnel"] / max(prev_week["photos"], 1)
    crew_trend = ((this_week["personnel"] / max(this_week["photos"], 1)) - prev_rate) / max(prev_rate, 1.0)

    last = last_photo_date(item["id"], on)
    gap = (on - last).days if last else 30

    start = _d(item["planned_start"])
    end = _d(item["planned_end"])
    duration = max((end - start).days, 1)
    elapsed = min(max((on - start).days / duration, 0.0), 1.0)

    return {
        "progress_variance": round(actual - planned, 2),
        "crew_ratio": round(min(max(crew_ratio, 0), 3), 3),
        "crew_trend": round(min(max(crew_trend, -1), 1), 3),
        "equipment_rate": round(min(this_week["equipment_per_photo"], 6), 3),
        "photo_gap_days": float(min(gap, 60)),
        "open_alerts": float(open_alerts_for_item(item["id"])),
        "remaining_days": float(max((end - on).days, 0)),
        "elapsed_frac": round(elapsed, 3),
        "remaining_work": round(max(0.0, 100.0 - actual), 2),
    }


def project_risks(project_id: int, on: date | None = None, persist: bool = True) -> list[dict]:
    """Score every work item in a project and (optionally) store the scores."""
    on = on or db.today()
    bundle = risk.load()
    items = db.query("SELECT * FROM work_items WHERE project_id = ? ORDER BY planned_start, id", (project_id,))
    out = []
    for item in items:
        planned = db.planned_pct(item["planned_start"], item["planned_end"], on)
        status = item_status(item, on)
        if status != "active":
            # Nothing to predict: a finished item cannot be late, an item that has not
            # started has no evidence yet. Scoring those anyway is how a model ends up
            # saying "100% risk" about work that is already done.
            out.append({
                "item": item,
                "status": status,
                "planned_pct": planned,
                "variance": round(item["actual_pct"] - planned, 1),
                "features": item_features(item, on),
                "probability": None,
                "level": "none",
                "factors": [],
                "model_version": bundle["model_version"],
            })
            continue
        feats = item_features(item, on)
        result = risk.score(feats, bundle)
        out.append({
            "item": item,
            "status": status,
            "planned_pct": planned,
            "variance": round(item["actual_pct"] - planned, 1),
            "features": feats,
            **result,
        })
    if persist:
        now = datetime.now().isoformat(timespec="seconds")
        for r in out:
            if r["probability"] is None:
                continue
            db.execute(
                """INSERT INTO risk_scores (work_item_id, computed_at, probability, level, factors_json, model_version)
                   VALUES (?,?,?,?,?,?)""",
                (r["item"]["id"], now, r["probability"], r["level"], json.dumps(r["factors"]), r["model_version"]),
            )
    return out


# ---------------------------------------------------------------------------
# Alert rules
# ---------------------------------------------------------------------------

def _alert_exists(kind: str, work_item_id: int, on: date) -> bool:
    """An alert stays open until someone acknowledges it; it is not re-raised every day."""
    row = db.query_one(
        "SELECT id FROM alerts WHERE kind = ? AND work_item_id = ? AND acknowledged = 0",
        (kind, work_item_id),
    )
    return row is not None


def _add_alert(project_id: int, work_item_id: int | None, photo_id: int | None,
               detection_id: int | None, kind: str, severity: str, title: str, message: str,
               created_at: str) -> int:
    return db.execute(
        """INSERT INTO alerts (project_id, work_item_id, photo_id, detection_id, kind, severity, title, message, created_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (project_id, work_item_id, photo_id, detection_id, kind, severity, title, message, created_at),
    )


def evaluate_alerts(project_id: int, on: date | None = None) -> int:
    """
    Run the alert rules for a project as of `on`. Returns how many new alerts were raised.
    Rules look at stored evidence only; each alert keeps the photo that triggered it.
    """
    on = on or db.today()
    created = 0
    items = db.query("SELECT * FROM work_items WHERE project_id = ?", (project_id,))
    risks = {r["item"]["id"]: r for r in project_risks(project_id, on, persist=True)}

    for item in items:
        wid = item["id"]
        planned = db.planned_pct(item["planned_start"], item["planned_end"], on)
        this_week = photo_stats_for_item(wid, on, 7)
        prev_week = photo_stats_for_item(wid, on - timedelta(days=7), 7)
        active = item_status(item, on) == "active"
        stamp = f"{on.isoformat()}T12:00:00"

        # 1. Progress behind plan by 10 points or more.
        variance = item["actual_pct"] - planned
        if variance <= -10 and not _alert_exists("behind_plan", wid, on):
            last_photo = db.query_one(
                "SELECT id FROM photos WHERE work_item_id = ? AND date(captured_at) <= ? ORDER BY captured_at DESC LIMIT 1",
                (wid, on.isoformat()),
            )
            _add_alert(project_id, wid, last_photo["id"] if last_photo else None, None,
                       "behind_plan", "high",
                       f"{item['name']}: {abs(variance):.0f} points behind plan",
                       f"Actual progress is {item['actual_pct']:.0f}% against {planned:.0f}% planned on {on.isoformat()}.",
                       stamp)
            created += 1

        # 2. Workforce falling away compared with the previous week.
        cur_rate = this_week["personnel"] / max(this_week["photos"], 1)
        prev_rate = prev_week["personnel"] / max(prev_week["photos"], 1)
        if active and prev_week["photos"] >= 2 and this_week["photos"] >= 1 and prev_rate >= 1.5 \
                and cur_rate < prev_rate * 0.6 and not _alert_exists("workforce_drop", wid, on):
            photo = db.query_one(
                "SELECT id FROM photos WHERE work_item_id = ? AND date(captured_at) BETWEEN ? AND ? ORDER BY captured_at DESC LIMIT 1",
                (wid, (on - timedelta(days=6)).isoformat(), on.isoformat()),
            )
            _add_alert(project_id, wid, photo["id"] if photo else None, None,
                       "workforce_drop", "medium",
                       f"{item['name']}: crew down {100 - cur_rate / prev_rate * 100:.0f}% this week",
                       f"Workers per photo fell from {prev_rate:.1f} last week to {cur_rate:.1f} this week.",
                       stamp)
            created += 1

        # 3. Equipment on site with nobody working around it.
        if active and not _alert_exists("idle_equipment", wid, on):
            row = db.query_one(
                """SELECT p.id AS photo_id, d.id AS det_id, d.confidence
                   FROM photos p JOIN detections d ON d.photo_id = p.id
                   WHERE p.work_item_id = ? AND d.category = 'equipment'
                     AND date(p.captured_at) BETWEEN ? AND ?
                     AND p.n_personnel = 0
                   ORDER BY p.captured_at DESC, d.confidence DESC LIMIT 1""",
                (wid, (on - timedelta(days=6)).isoformat(), on.isoformat()),
            )
            if row:
                _add_alert(project_id, wid, row["photo_id"], row["det_id"],
                           "idle_equipment", "medium",
                           f"{item['name']}: equipment on site, no workers detected",
                           "A photo from this week shows equipment but no people around it. Worth a site check.",
                           stamp)
                created += 1

        # 4. No photographic evidence for an active item.
        last = last_photo_date(wid, on)
        gap = (on - last).days if last else 99
        if active and gap >= 5 and not _alert_exists("evidence_gap", wid, on):
            _add_alert(project_id, wid, None, None,
                       "evidence_gap", "low",
                       f"{item['name']}: no photo evidence for {gap} days",
                       "Progress on this item cannot be verified from site photos this week.",
                       stamp)
            created += 1

        # 5. Safety gear: someone in frame without a hard hat or a hi-vis vest.
        if active and not _alert_exists("no_ppe", wid, on):
            rows = db.query(
                """SELECT p.id AS photo_id, d.id AS det_id, d.label, d.confidence
                   FROM photos p JOIN detections d ON d.photo_id = p.id
                   WHERE p.work_item_id = ? AND d.category = 'safety_risk'
                     AND date(p.captured_at) BETWEEN ? AND ?
                   ORDER BY d.confidence DESC""",
                (wid, (on - timedelta(days=6)).isoformat(), on.isoformat()),
            )
            if rows:
                top = rows[0]
                severity = "high" if len(rows) >= 5 else "medium"
                _add_alert(project_id, wid, top["photo_id"], top["det_id"],
                           "no_ppe", severity,
                           f"{item['name']}: {len(rows)} safety-gear gap(s) seen this week",
                           f"{top['label']} detected at {top['confidence'] * 100:.0f}% confidence. "
                           "Check PPE on site and brief the crew.",
                           stamp)
                created += 1

        # 6. Model says high risk.
        r = risks.get(wid)
        if r and r.get("status") == "active" and r["level"] == "high" and not _alert_exists("risk_high", wid, on):
            last_photo = db.query_one(
                "SELECT id FROM photos WHERE work_item_id = ? AND date(captured_at) <= ? ORDER BY captured_at DESC LIMIT 1",
                (wid, on.isoformat()),
            )
            why = "; ".join(f["text"] for f in r["factors"][:2])
            _add_alert(project_id, wid, last_photo["id"] if last_photo else None, None,
                       "risk_high", "high",
                       f"Delay risk {r['probability'] * 100:.0f}% on {item['name']}",
                       f"Model: {why}." if why else "Model flagged this item as high risk.",
                       stamp)
            created += 1

    return created
